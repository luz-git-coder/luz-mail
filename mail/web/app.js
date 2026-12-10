// SPDX-License-Identifier: MIT
// Interface de Luz Mail. Rendu par createElement / textContent seulement : le contenu d'un mail vient d'un tiers
// et s'affiche comme du texte.
// La page ne lit aucun jeton : la session tient dans un cookie HttpOnly, chaque écriture porte l'en-tête
// X-Luz-Requete: 1, une réponse 401 dit que la session est fermée. Les jetons d'action viennent des aperçus.
// Mise en page en grille (boîtes, liste, lecture) : le script pose des attributs data-*, la feuille de style
// fait le reste. Navigation par l'adresse (#boite, #tris…) et au clavier.
'use strict';

// --- Langue ----------------------------------------------------------------------------------
// Ordre : ?lang=, puis le choix gardé dans Réglages, puis la langue du navigateur. Sans textes.js, la page reste en français.
const LANGUE = (() => {
  const permise = v => v === 'fr' || v === 'en';
  let choix = null;
  try { choix = new URLSearchParams(location.search).get('lang'); } catch (e) { choix = null; }
  if (!permise(choix)) choix = memoire('luz-mail-langue');
  if (!permise(choix)) choix = typeof navigator !== 'undefined' && /^fr\b/i.test(navigator.language || '') ? 'fr' : 'en';
  return typeof TEXTES === 'object' && TEXTES && TEXTES[choix] ? choix : 'fr';
})();
const LOCALE = LANGUE === 'en' ? 'en-GB' : 'fr-FR';
function tx(texte) {
  if (LANGUE === 'fr') return texte;
  const t = TEXTES[LANGUE][texte];
  return typeof t === 'string' ? t : texte;
}
// Texte du serveur avec des nombres (plafond, version) : la clé les remplace par %d, la traduction les reprend dans l'ordre.
function txNombres(texte) {
  if (LANGUE === 'fr') return texte;
  const nombres = texte.match(/\d+/g) || [];
  const t = TEXTES[LANGUE][texte.replace(/\d+/g, '%d')];
  if (typeof t !== 'string') return tx(texte);
  let i = 0;
  return t.replace(/%d/g, () => (i < nombres.length ? nombres[i++] : ''));
}
// Les textes fixes de la page sont écrits en français dans index.html ; on les remplace à l'ouverture.
function traduirePage() {
  document.documentElement.lang = LANGUE;
  if (LANGUE === 'fr') return;
  const remplacer = brut => {
    const cle = brut.replace(/\s+/g, ' ').trim();
    const t = cle ? TEXTES[LANGUE][cle] : undefined;
    return typeof t === 'string' ? brut.replace(/\S[\s\S]*\S|\S/, () => t) : null;
  };
  const marche = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = marche.nextNode(); n; n = marche.nextNode()) {
    const t = remplacer(n.nodeValue);
    if (t !== null) n.nodeValue = t;
  }
  for (const e of document.querySelectorAll('[title], [aria-label], [placeholder], [alt]')) {
    for (const a of ['title', 'aria-label', 'placeholder', 'alt']) {
      const v = e.getAttribute(a);
      const t = v ? remplacer(v) : null;
      if (t !== null) e.setAttribute(a, t);
    }
  }
}
traduirePage();

// Seule table des routes appelées (contrôlée contre mail/routes.py par tests/m4).
const ROUTES = {
  etat: '/api/etat',
  boites: '/api/boites',
  messages: '/api/messages',
  message: '/api/messages/{id}',
  etiquettes: '/api/etiquettes',
  etiqueter: '/api/messages/{id}/etiquettes',
  regles: '/api/regles',
  passes: '/api/passes',
  passe: '/api/passes/{id}',
  journal: '/api/journal',
  reglages: '/api/reglages',
  groupe: '/api/groupe/apercu',
  corbeilleApercu: '/api/corbeille/apercu',
  corbeilleExecuter: '/api/corbeille/executer',
  releve: '/api/releve',
  releveEtat: '/api/releve/etat',
  releveArreter: '/api/releve/arreter',
  prereglages: '/api/boites/prereglages',
  boiteCreer: '/api/boites',
  boiteTester: '/api/boites/tester',
  boiteModifier: '/api/boites/{id}/modifier',
  boiteMotDePasse: '/api/boites/{id}/mot-de-passe',
  boiteRetirer: '/api/boites/{id}/retirer',
  boiteLibelles: '/api/boites/{id}/libelles',
  boiteLibellesReporter: '/api/boites/{id}/libelles/reporter',
  simuler: '/api/tri/simuler',
  apercu: '/api/tri/apercu',
  regleCreer: '/api/regles',
  regleActiver: '/api/regles/{id}/activer',
  regleRetirer: '/api/regles/{id}/retirer',
  appliquer: '/api/tri/{id}/appliquer',
  apercuAnnulation: '/api/tri/{id}/apercu-annulation',
  annuler: '/api/tri/{id}/annuler',
  effacer: '/api/donnees/effacer',
  assistant: '/api/assistant',
  assistantActiver: '/api/assistant/activer',
  activite: '/api/assistant/activite',
  propositions: '/api/assistant/propositions',
  accepter: '/api/assistant/propositions/{id}/accepter',
  refuser: '/api/assistant/propositions/{id}/refuser',
  // brouillons et envoi sur clic
  brouillons: '/api/brouillons',
  brouillon: '/api/brouillons/{id}',
  brouillonCreer: '/api/brouillons',
  brouillonRepondre: '/api/brouillons/repondre',
  brouillonModifier: '/api/brouillons/{id}/modifier',
  brouillonAbandonner: '/api/brouillons/{id}/abandonner',
  brouillonParti: '/api/brouillons/{id}/parti',
  brouillonPasParti: '/api/brouillons/{id}/pas-parti',
  envoiApercu: '/api/envois/apercu',
  envoiExecuter: '/api/envois/{id}/executer',
  // assistant par clé d'API : clé et discussion
  api: '/api/assistant/api',
  apiConfigurer: '/api/assistant/api/configurer',
  apiRetirerCle: '/api/assistant/api/retirer-cle',
  discApercu: '/api/assistant/discussion/apercu',
  discDemander: '/api/assistant/discussion/demander',
  discContinuer: '/api/assistant/discussion/continuer',
  discArreter: '/api/assistant/discussion/arreter',
  discEffacer: '/api/assistant/discussion/effacer',
  apiPlafonds: '/api/assistant/api/plafonds',
};
const PAGE = 50;
const SESSION_FERMEE = tx('Session fermée : rouvrez Luz Mail depuis son lanceur.');

// --- Libellés ---------------------------------------------------------------------------
const ERREURS = {
  pas_de_corbeille: 'Votre boîte n’annonce pas de corbeille : rien n’est déplacé. Indiquez-la dans « Dossier corbeille du serveur », sous « Réglages avancés » de la boîte.',
  corbeille_perimee: 'Les messages ont changé depuis l’aperçu : rien n’est déplacé. Relancez l’action.',
  session_fermee: SESSION_FERMEE,
  releve_en_cours: 'Une relève est en cours : attendez sa fin ou arrêtez-la.',
  non_configure: 'Saisissez d’abord le fournisseur, l’adresse, le modèle et votre clé dans l’écran Assistant IA.',
  prise_eteinte: 'Branchez l’assistant et confiez au moins une boîte dans l’écran Assistant IA.',
  apercu_perime: 'Ce qui partirait a changé depuis l’aperçu : rien n’est parti. Revoyez l’aperçu.',
  jeton_invalide: 'Aperçu expiré ou déjà utilisé : rien n’est parti. Revoyez l’aperçu.',
  cle_absente: 'Clé d’API absente du coffre : saisissez-la de nouveau.',
  service_ia: 'Le service d’IA n’a pas répondu correctement, rien n’a été appliqué : vérifiez l’adresse, le modèle et la clé.',
  hors_confiance: 'Un message choisi n’est pas dans une boîte confiée à l’assistant : rien n’est parti.',
  fournisseur_refuse: 'Fournisseur non proposé : ses conditions d’API n’ont pas été lues.',
  port_luz_mail: 'Ce port est celui de Luz Mail, rien n’est parti : saisissez le port de votre modèle.',
  adresse_invalide: 'Adresse refusée : une adresse sécurisée en https vers le service, ou 127.0.0.1 pour un modèle local.',
  lecture_requise: 'Cochez « J’ai lu » pour enregistrer la clé.',
  envoi_desactive: 'L’envoi depuis Luz Mail est éteint : Réglages, « Envoi de messages ».',
  envoi_indisponible: 'Une boîte de démonstration ne peut pas envoyer.',
  smtp_non_regle: 'Le serveur d’envoi de cette boîte n’est pas réglé : réglez-le dans l’écran Boîtes.',
  destinataire_change: 'Les destinataires ne sont plus ceux d’origine : vérifiez-les, cochez « J’ai vu que le destinataire a changé » puis recommencez.',
  confirmation_fausse: 'L’adresse retapée ne correspond pas : rien n’est parti. Recommencez « Envoyer… ».',
  brouillon_modifie: 'Le brouillon a changé depuis l’aperçu : rien n’est parti. Recommencez « Envoyer… ».',
  brouillon_invalide: 'Brouillon à corriger : vérifiez la boîte, les adresses et l’objet.',
  brouillon_clos: 'Ce brouillon a déjà été envoyé ou abandonné.',
  envoi_a_verifier: 'Le message est peut-être parti : regardez vos messages envoyés avant de réessayer.',
  pas_a_verifier: 'Ce brouillon n’attend plus de vérification. Rechargez la page.',
  envoi_echoue: 'Le serveur d’envoi a refusé ou n’a pas répondu : rien n’est marqué envoyé.',
  plan_perime: 'Les messages ont changé depuis la préparation. Recommencez.',
  passe_trop_grande: 'Trente changements au plus à la fois sur cette boîte : décochez-en, puis recommencez.',
  jeton_refuse: 'Cette confirmation n’est plus valable : le délai de 10 minutes est dépassé, ou elle a déjà servi. Recommencez.',
  recherche_invalide: 'La recherche est trop longue : 200 caractères au plus.',
  limite_invalide: 'La liste demandée est trop longue.',
  tri_invalide: 'Ce tri de la liste n’est pas reconnu.',
  decalage_invalide: 'Cette page de la liste n’existe pas.',
  aucune_regle: 'Cochez au moins une règle à essayer.',
  regles_invalides: 'Le choix des règles n’a pas été compris. Rechargez la page.',
  regle_invalide: 'Une règle n’est pas valable.',
  regle_inconnue: 'Cette règle n’existe plus. Rechargez la page.',
  ordre_invalide: 'L’ordre de la règle n’est pas valable.',
  actif_invalide: 'Le changement d’état n’a pas été compris.',
  message_inconnu: 'Ce message n’existe plus.',
  messages_invalides: 'La sélection n’est pas valable : 200 messages au plus.',
  action_invalide: 'Cette action n’est pas reconnue.',
  etiquette_invalide: 'L’étiquette doit faire de 1 à 60 caractères.',
  passe_inconnue: 'Ce tri n’existe plus.',
  decochees_invalides: 'Le choix des changements n’a pas été compris. Simulez de nouveau.',
  reglage_inconnu: 'Ce réglage n’est pas reconnu.',
  reglage_invalide: 'Cette valeur de réglage n’est pas reconnue.',
  rien_a_modifier: 'Aucun réglage à enregistrer.',
  trousseau_indisponible: 'Le trousseau de cet ordinateur n’est pas disponible : aucun mot de passe ne peut être enregistré.',
  echeance: 'Pas de réponse de Luz Mail dans le délai : l’action a peut-être abouti, rechargez la page pour voir l’état réel.',
  reseau: 'Ce lancement de Luz Mail est terminé ou injoignable : relancez Luz Mail ou passez sur l’onglet du lancement '
    + 'en cours, rien de ce qui était déjà enregistré n’est perdu.',   // dire quoi faire
  reponse_illisible: 'Réponse illisible de l’application.',
};
// Refus d'une action, message par message : ce qu'il faut faire.
const MOTIFS_REFUS = {
  releve_attendue: tx('Relevez d’abord cette boîte.'),
  corbeille_non_prise_en_charge: tx('Cette boîte n’a pas de corbeille utilisable par Luz Mail.'),
  erreur_connecteur: tx('Le serveur n’a pas répondu : réessayez plus tard.'),
  dossier_suggestions_preexistant: tx('Le dossier des suggestions existait déjà : confirmez-le d’abord.'),
  action_refusee: tx('Le serveur ou le réglage de cette boîte ne permet pas cette action.'),
  libelle_refuse: tx('Libellé absent à la relecture.'),
};
// Libellés envoyés mais absents à la relecture : comptés à part des autres refus.
function refusLibelles(b) {
  const n = (b && b.libelles_refuses) || 0;
  return n ? accord(n, tx('libellé refusé par votre messagerie'), tx('libellés refusés par votre messagerie')) : '';
}
function autresEchecs(b) {
  return ((b && b.echecs) || []).filter(x => !(x && x.motif === 'libelle_refuse'));
}
// Action partie au serveur sans résultat connu : plus rien sur ce message avant une relève complète.
function texteARapprocher(b) {
  const n = ((b && b.a_rapprocher) || []).length;
  if (!n) return '';
  return n < 2 ? tx(' Relevez cette boîte : le résultat de cette action n’est pas connu.')
    : tx(' Relevez les boîtes concernées : le résultat de ') + n + tx(' actions n’est pas connu.');
}
function raisonsRefus(echecs) {
  const phrases = [...new Set((echecs || []).map(x => MOTIFS_REFUS[x && x.motif] || MOTIFS_REFUS.action_refusee))];
  return phrases.length ? ' (' + phrases.join(' ') + ')' : '';
}
const ERREURS_HTTP = {
  400: tx('La demande n’a pas été comprise.'),
  401: SESSION_FERMEE,
  403: tx('L’application a refusé cette action. Rechargez la page.'),
  404: tx('Élément introuvable.'),
  409: tx('Cet élément n’est plus dans un état qui permet cette action. Rechargez l’écran.'),
  413: tx('La demande est trop volumineuse.'),
  421: tx('Adresse de l’application inattendue. Ouvrez Luz Mail depuis son lanceur.'),
  422: tx('La demande n’est pas valable.'),
  501: tx('Cette fonction n’est pas encore disponible.'),
};
// Mêmes noms que `regles.DOSSIERS_SUGGESTIONS` : celui de la langue à la création, jamais renommé. Luz Mail ne supprime jamais.
const DOSSIERS_SUGGESTIONS = ['Suggestions de suppression', 'Deletion suggestions'];
const estSuggestions = nom => DOSSIERS_SUGGESTIONS.includes(nom);
const LIBELLE_SUGGERER = tx('Proposer à la suppression, dans le dossier Suggestions de suppression');
const libelleSuggerer = nom => nom ? tx('Proposer à la suppression, dans « ') + nom + tx(' »') : LIBELLE_SUGGERER;
const nomSuggestions = a => ((a.operations || []).map(o => o.parametres && o.parametres.dossier).find(estSuggestions))
  || (LANGUE === 'en' ? DOSSIERS_SUGGESTIONS[1] : DOSSIERS_SUGGESTIONS[0]);
const ACTIONS = {
  etiqueter: p => p.etiquette ? tx('Étiqueter « ') + p.etiquette + tx(' »') : tx('Poser une étiquette'),
  retirer_etiquette: p => p.etiquette ? tx('Retirer l’étiquette « ') + p.etiquette + tx(' »') : tx('Retirer une étiquette'),
  deplacer: p => estSuggestions(p.dossier) ? libelleSuggerer(p.dossier)
    : p.dossier ? tx('Déplacer vers « ') + nomDossier(p.dossier) + tx(' »') : tx('Déplacer'),
  suggerer_suppression: () => LIBELLE_SUGGERER,
  remettre_en_place: () => tx('Remettre en place'),
  archiver: () => tx('Archiver'),
  desarchiver: () => tx('Sortir des archives'),
  marquer_lu: () => tx('Marquer comme lu'),
  marquer_non_lu: () => tx('Marquer comme non lu'),
  drapeau: () => tx('Ajouter un drapeau'),
  retirer_drapeau: () => tx('Retirer le drapeau'),
  preparer_brouillon: () => tx('Préparer un brouillon de réponse, jamais envoyé'),
};
const STATUTS_OPERATION = {prevue: tx('Prévu'), decochee: tx('Écarté par vous'), appliquee: tx('Appliqué'), annulee: tx('Défait'),
  conflit: tx('Non fait : le message avait changé'), echec: tx('Non fait : refusé')};
const ETATS_PASSE = {simulee: tx('Tri simulé, non appliqué'), appliquee: tx('Tri appliqué'), annulee: tx('Tri annulé')};
const ETATS_REGLE = {active: tx('Active'), inactive: tx('Inactive'), proposee: tx('Proposée, à valider')};
const AUTEURS_BROUILLON = {utilisateur: tx('Écrit par vous'), regle: tx('Préparé par une règle'), ia: tx('Proposé par l’assistant')};
const AUTEURS = {utilisateur: tx('Vous'), regle: tx('Une règle'), ia: tx('L’assistant'), application: tx('L’application')};
const ETATS_BOITE = {pret: tx('Prête'), releve: tx('Relevée'), erreur: tx('En erreur'), desactivee: tx('Désactivée'),
  jamais_relevee: tx('Jamais relevée : aucune connexion réussie')};
const CONNECTEURS = {factice: tx('Démonstration'), imap_smtp: 'IMAP'};
const DOSSIERS = {INBOX: tx('Réception')};
const CATEGORIES = {tri: tx('Tris'), operation: tx('Changements'), groupe: tx('Sélections'), etiquette: tx('Étiquettes'), releve: tx('Relèves'),
  regle: tx('Règles'), reglage: tx('Réglages'), assistant: tx('Assistant IA'), envoi: tx('Brouillons et envois'), autre: tx('Autres')};
const EVENEMENTS = {
  brouillon_cree: tx('Brouillon écrit'), brouillon_modifie: tx('Brouillon modifié'), brouillon_abandonne: tx('Brouillon abandonné'),
  envoi_apercu: tx('Aperçu d’envoi préparé'), envoi_fait: tx('Message envoyé'), envoi_refuse: tx('Envoi refusé : rien n’est parti'),
  envoi_echec: tx('Envoi échoué : rien n’est parti'), envoi_copie_faite: tx('Copie rangée dans « Envoyés »'),
  envoi_copie_echec: tx('Message parti, copie dans « Envoyés » non faite'),
  tri_apercu: tx('Tri simulé'), tri_applique: tx('Tri appliqué'), tri_annule: tx('Tri annulé'), tri_interrompu: tx('Tri interrompu'),
  tri_refuse_plan_perime: tx('Tri refusé : les messages avaient changé'), tri_refuse_decochees: tx('Tri refusé : choix des changements non compris'),
  operation_appliquee: tx('Changement fait'), operation_annulee: tx('Changement défait'),
  operation_a_rapprocher: tx('Résultat inconnu : relevez cette boîte'), annulation_a_rapprocher: tx('Résultat inconnu : relevez cette boîte'),
  corbeille_a_rapprocher: tx('Résultat inconnu : relevez cette boîte'), releve_rapprochee: tx('Boîte relevée : résultats inconnus levés'),
  annulation_conflit: tx('Changement laissé en place : le message avait changé'), annulation_interrompue: tx('Annulation interrompue'),
  tri_annule_en_partie: tx('Tri annulé en partie : des changements restent en place'),
  groupe_apercu: tx('Action préparée sur une sélection'),
  boite_libelles: tx('Réglage des libellés changé'),
  libelles_report_apercu: tx('Report des étiquettes préparé'),
  etiquette_posee: tx('Étiquette posée'), etiquette_retiree: tx('Étiquette retirée'),
  releve: tx('Boîtes relevées'), uidvalidite_changee: tx('Dossier renuméroté par le serveur de messagerie'), releve_dossier_echec: tx('Dossier non relevé'),
  regle_creee: tx('Règle créée'), regle_activee: tx('Règle activée'), regle_desactivee: tx('Règle désactivée'),
  regle_modifiee: tx('Règle modifiée'), regle_retiree: tx('Règle retirée'), reglage_modifie: tx('Réglage modifié'),
  boite_ajoutee: tx('Boîte ajoutée'), boite_modifiee: tx('Boîte modifiée'), boite_retiree: tx('Boîte retirée de Luz Mail'),
  boite_secret_saisi: tx('Mot de passe saisi pour ce lancement'),
  assistant_active: tx('Assistant branché'), assistant_desactive: tx('Assistant débranché'),
  assistant_boites: tx('Boîtes confiées à l’assistant modifiées'),
  assistant_proposition_acceptee: tx('Proposition de l’assistant acceptée'), assistant_proposition_refusee: tx('Proposition de l’assistant refusée'),
  assistant_proposition_sans_effet: tx('Proposition de l’assistant sans effet'), assistant_proposition_en_echec: tx('Proposition de l’assistant en échec'),
  corbeille_message: tx('Message mis à la corbeille'), corbeille_clic: tx('Mise à la corbeille'),
  operation_echec: tx('Changement non fait'), operation_conflit: tx('Changement non fait : le message avait changé'),
  tri_refuse_passe_trop_grande: tx('Tri refusé : trop de changements d’un coup'),
  libelle_deja_present: tx('Libellé déjà présent : rien n’est posé'), libelle_non_reporte: tx('Étiquette non reportée en libellé'),
  boite_secret_oublie: tx('Mot de passe oublié'), boite_identites_oubliees: tx('Compte de la boîte changé'),
  envoi_commence: tx('Envoi commencé'), envoi_a_verifier: tx('Envoi à vérifier : il est peut-être parti'),
  envoi_partiel: tx('Envoi refusé pour une partie des destinataires'),
  envoi_verifie_parti: tx('Envoi confirmé : il est parti'), envoi_verifie_non_parti: tx('Envoi confirmé : il n’est pas parti'),
  assistant_apercu: tx('Proposition de l’assistant simulée'),
  assistant_lister_boites: tx('L’assistant a lu la liste des boîtes'), assistant_lister_messages: tx('L’assistant a lu une liste de messages'),
  assistant_lire_message: tx('L’assistant a lu un message'), assistant_lire_regles: tx('L’assistant a lu les règles'),
  assistant_lister_etiquettes: tx('L’assistant a lu les étiquettes'), assistant_lister_propositions: tx('L’assistant a relu ses propositions'),
  assistant_proposer_tri: tx('L’assistant a proposé un tri'), assistant_proposer_regle: tx('L’assistant a proposé une règle'),
  assistant_proposer_brouillon: tx('L’assistant a proposé un brouillon'),
  assistant_api_configure: tx('Assistant par clé d’API réglé'), assistant_api_cle_retiree: tx('Clé d’API retirée'),
  assistant_api_erreur: tx('Échange avec l’assistant en erreur'), assistant_api_tour: tx('Échange avec l’assistant'),
};
const GROUPES = {'groupe-lu': 'marquer_lu', 'groupe-non-lu': 'marquer_non_lu', 'groupe-archiver': 'archiver',
  'groupe-suggerer': 'suggerer_suppression', 'groupe-remettre': 'remettre_en_place'};
const PARTS_LISTE = [64, 55, 47, 40, 34, 29, 24];   // part de la liste (en %) pour chaque palier de data-largeur
// Seule la réponse à la dernière demande de liste ou de lecture est affichée.
let tourListe = 0, tourLecture = 0;
let focusReplier = null;

// --- État de la page ----------------------------------------------------------------------
const etat = {
  boites: new Map(), teintes: new Map(), regles: new Map(), messages: new Map(), replies: new Set(), autresOuverts: new Set(),
  boite: '', dossier: '', decalage: 0, total: 0, nonLus: false, liste: [], lignes: new Map(), curseur: -1,
  selection: new Set(), messageOuvert: null, groupe: null, annulable: null,
  brouillonOuvert: '', brouillonVu: null, envoi: null, envoiActif: false,
  plan: null, cochees: new Set(), presentation: 'message', annulation: null,
  journal: [], journalSuite: null, deplies: new Map(), passesParId: new Map(), categorie: '', sessionFermee: false,
};

// --- Petits outils ------------------------------------------------------------------------
const $ = id => document.getElementById(id);
function el(parent, type, texte, classe) {
  const e = document.createElement(type);
  if (texte !== undefined && texte !== null) e.textContent = String(texte);
  if (classe) e.className = classe;
  if (parent) parent.appendChild(e);
  if (type === 'td' && parent && parent.parentElement) {
    const table = parent.parentElement.closest('table');
    const titre = table && table.querySelectorAll('thead th')[e.cellIndex];
    if (titre && classe !== 'vide-tableau') e.dataset.titre = titre.textContent.trim();
  }
  return e;
}
function bouton(parent, texte, classe) { const b = el(parent, 'button', texte, classe); b.type = 'button'; return b; }
function vider(e) { e.textContent = ''; return e; }
// Icône clonée depuis les modèles de la page (aucune fabrication de SVG ici).
function icone(nom) {
  const m = document.querySelector('#modeles-icones [data-icone="' + nom + '"]');
  return m ? m.cloneNode(true) : document.createElement('span');
}
// Accord d'un compte : 0 et 1 au singulier, au-delà au pluriel.
function accord(n, singulier, pluriel) {
  const un = LANGUE === 'fr' ? Math.abs(n) < 2 : Math.abs(n) === 1;
  return n + ' ' + (un ? singulier : pluriel);
}
// Nom affiché d'un dossier : d'après son rôle quand un seul dossier de la boîte l'a, sinon son nom sans « [Gmail]/ ».
// Les routes, les règles et les aperçus gardent le vrai nom.
const NOMS_ROLES = {reception: tx('Réception'), envoyes: tx('Envoyés'), brouillons: tx('Brouillons'), corbeille: tx('Corbeille'),
  indesirables: tx('Indésirables'), archive: tx('Archives')};
function nomSansPrefixe(nom) { return String(nom || '').replace(/^\[Gmail\]\//, ''); }
function nomDansBoite(b, nom) {
  const dossiers = (b && b.dossiers) || [];
  const d = dossiers.find(x => x.nom === nom);
  if (!d || !NOMS_ROLES[d.role] || dossiers.filter(x => x.role === d.role).length > 1) return DOSSIERS[nom] || nomSansPrefixe(nom);
  return d.role === 'archive' && nom !== nomSansPrefixe(nom) ? nomSansPrefixe(nom) : NOMS_ROLES[d.role];
}
function nomDossier(d, boite) {
  if (!d) return '';
  if (boite !== undefined) return nomDansBoite(etat.boites.get(boite), d);
  const noms = new Set([...etat.boites.values()].filter(b => (b.dossiers || []).some(x => x.nom === d)).map(b => nomDansBoite(b, d)));
  return noms.size === 1 ? [...noms][0] : DOSSIERS[d] || nomSansPrefixe(d);
}
function nomBoite(id) { const b = etat.boites.get(id); return b ? b.nom_affiche : tx('Boîte retirée'); }
function nomRegle(id) { const r = etat.regles.get(id); return r ? tx('« ') + r.nom + tx(' »') : tx('une règle retirée depuis'); }
function teinte(idBoite) { return 'teinte-' + (etat.teintes.get(idBoite) || 1); }
function libelleAction(action, parametres) {
  const f = ACTIONS[action];
  return f ? f(parametres || {}) : tx('Action non reconnue');
}
function date(iso, courte) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d.getTime())) return '';
  const aujourdhui = new Date();
  if (courte && d.toDateString() === aujourdhui.toDateString()) {
    return d.toLocaleTimeString(LOCALE, {hour: '2-digit', minute: '2-digit'});
  }
  if (courte && d.getFullYear() === aujourdhui.getFullYear()) return d.toLocaleDateString(LOCALE, {day: 'numeric', month: 'short'});
  if (courte) return d.toLocaleDateString(LOCALE, {day: '2-digit', month: '2-digit', year: '2-digit'});
  return d.toLocaleString(LOCALE, {weekday: 'short', day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit'});
}
function taille(octets) {
  if (typeof octets !== 'number') return '';
  if (octets < 1024) return octets + tx(' octets');
  if (octets < 1024 * 1024) return Math.round(octets / 1024) + tx(' Ko');
  return (octets / 1024 / 1024).toFixed(1).replace('.', LANGUE === 'fr' ? ',' : '.') + tx(' Mo');
}
// Initiale affichée dans la pastille de l'expéditeur (« Marie Durand <m@d.fr> » -> « M »).
function initiale(expediteur) {
  const t = String(expediteur || '').replace(/["'<>]/g, ' ').trim();
  const c = t.charAt(0).toUpperCase();
  return /[A-ZÀ-Ý0-9]/.test(c) ? c : '?';
}
// Ce qu'une opération change, en clair (« Non lu → Lu »).
function changement(avant, apres) {
  if (!avant || !apres) return '';
  const morceaux = [];
  if (avant.lu !== apres.lu) morceaux.push(apres.lu ? tx('Non lu → Lu') : tx('Lu → Non lu'));
  if (avant.drapeau !== apres.drapeau) morceaux.push(apres.drapeau ? tx('Sans drapeau → Drapeau') : tx('Drapeau → Sans drapeau'));
  if (avant.archive !== apres.archive) morceaux.push(apres.archive ? tx('Réception → Archives') : tx('Archives → Réception'));
  if (avant.dossier !== apres.dossier) morceaux.push(tx('« ') + nomDossier(avant.dossier) + tx(' » → « ') + nomDossier(apres.dossier) + tx(' »'));
  const ea = new Set(avant.etiquettes || []), ep = new Set(apres.etiquettes || []);
  for (const e of ep) if (!ea.has(e)) morceaux.push('+ ' + tx('« ') + e + tx(' »'));
  for (const e of ea) if (!ep.has(e)) morceaux.push('− ' + tx('« ') + e + tx(' »'));
  return morceaux.join(' · ');
}
function memoire(cle, valeur) {
  try {
    if (valeur === undefined) return localStorage.getItem(cle);
    localStorage.setItem(cle, valeur);
  } catch (e) { /* stockage refusé : le choix vaut pour cette page seulement */ }
  return null;
}

// --- Appels au serveur ------------------------------------------------------------------------
class ErreurApi extends Error {
  constructor(code, statut, detail) {
    super(tx(ERREURS[code] || '') || ERREURS_HTTP[statut] || tx('L’action n’a pas abouti.'));
    this.code = code; this.statut = statut; this.detail = typeof detail === 'string' ? detail : '';
  }
}
function adresse(nom, id, requete) {
  let r = ROUTES[nom];
  // Un identifiant de la forme admise par le serveur (lettres, chiffres, « _ - : . ») passe tel quel.
  // Toute autre forme est encodée (et sera refusée par le serveur).
  if (id !== undefined) r = r.replace('{id}', /^[A-Za-z0-9][A-Za-z0-9_\-:.]{0,99}$/.test(String(id)) ? String(id) : encodeURIComponent(id));
  return requete ? r + '?' + requete : r;
}
// Le serveur traite une relève, un tri ou une annulation jusqu'au bout avant de répondre à autre chose.
const ATTENTES = {releve: tx('Relève en cours…'), appliquer: tx('Tri en cours…'), annuler: tx('Annulation en cours…'),
  libelles: tx('Report des libellés en cours…')};
const RELANCEURS = ['relever', 'gerer-relever-tout', 'boite-relever-maintenant', 'appliquer', 'confirmer-annulation',
  'confirmer-libelles', 'confirmer-groupe', 'confirmer-lecture', 'info-annuler'];
const enAttente = [];
// Échéance d'une requête : 15 min pour la relève, le tri et l'annulation (et pour toute requête pendant l'un d'eux, que
// le serveur fait attendre), car une première relève de plusieurs boîtes peut durer plusieurs minutes ; 2 min sinon.
const ECHEANCE_LONGUE_MS = 15 * 60 * 1000, ECHEANCE_MS = 2 * 60 * 1000;
function commencerAttente(nom) {
  const bloques = RELANCEURS.map(id => document.getElementById(id)).filter(b => b && !b.disabled);
  bloques.forEach(b => { b.disabled = true; });
  enAttente.push(bloques);
  $('attente').textContent = ATTENTES[nom];
  $('attente').hidden = false;
  document.documentElement.dataset.occupe = '1';
  return () => {
    enAttente.splice(enAttente.indexOf(bloques), 1);
    bloques.forEach(b => { b.disabled = false; });
    if (enAttente.length) return;
    $('attente').hidden = true;
    $('attente').textContent = '';
    delete document.documentElement.dataset.occupe;
  };
}
async function api(nom, options) {
  const o = options || {};
  if (ATTENTES[nom] && o.corps !== undefined && o.attente !== false) {
    const finir = commencerAttente(ATTENTES[o.attente] ? o.attente : nom);
    try { return await api(nom, Object.assign({}, o, {attente: false})); } finally { finir(); }
  }
  // Lecture : cookie de session seulement. Écriture : en plus l'en-tête X-Luz-Requete (aucun jeton lu dans la page).
  const init = o.corps === undefined ? {credentials: 'same-origin'} : {method: 'POST', credentials: 'same-origin',
    headers: {'Content-Type': 'application/json', 'X-Luz-Requete': '1'}, body: JSON.stringify(o.corps)};
  const minuteur = typeof AbortController === 'function' ? new AbortController() : null;
  const delai = Number(window.LUZ_ECHEANCE_MS) || (ATTENTES[nom] || enAttente.length ? ECHEANCE_LONGUE_MS : ECHEANCE_MS);
  const echeance = minuteur ? setTimeout(() => minuteur.abort(), delai) : null;
  if (minuteur) init.signal = minuteur.signal;
  try { return await lireReponse(nom, o, init, minuteur); } finally { clearTimeout(echeance); }
}
async function lireReponse(nom, o, init, minuteur) {
  let reponse;
  try { reponse = await fetch(adresse(nom, o.id, o.requete), init); } catch (e) { throw new ErreurApi(minuteur && minuteur.signal.aborted ? 'echeance' : 'reseau', 0); }
  if (reponse.status === 401) {
    etat.sessionFermee = true;
    document.documentElement.dataset.session = 'fermee';
    throw new ErreurApi('session_fermee', 401);
  }
  let donnees = null;
  try { donnees = await reponse.json(); } catch (e) { donnees = null; }
  if (minuteur && minuteur.signal.aborted) throw new ErreurApi('echeance', 0);
  if (!reponse.ok) throw new ErreurApi(donnees && donnees.erreur, reponse.status, donnees && donnees.detail);
  if (!donnees) throw new ErreurApi('reponse_illisible', reponse.status);
  return donnees;
}
function signaler(e) {
  // Une session fermée reste affichée : les erreurs suivantes n'en sont que la conséquence.
  $('erreur').textContent = etat.sessionFermee ? SESSION_FERMEE : (e && e.message ? e.message : String(e));
}
function informer(texte) { $('info').textContent = texte; }
function effacerAnnonces() {
  if (!etat.sessionFermee) $('erreur').textContent = '';
  informer('');
  $('info-annuler').hidden = true;
  etat.annulable = null;
}
function surClic(e, action) {
  e.addEventListener('click', () => { effacerAnnonces(); Promise.resolve().then(action).catch(signaler); });
}
// Bouton désactivé dès le premier clic, réactivé à la fin (`apres` dit s'il doit rester désactivé).
const clicsEnCours = new WeakSet();
function surClicUnique(e, action, apres) {
  e.addEventListener('click', () => {
    if (clicsEnCours.has(e)) return;
    clicsEnCours.add(e);
    e.disabled = true;
    effacerAnnonces();
    Promise.resolve().then(action).catch(signaler).finally(() => { clicsEnCours.delete(e); e.disabled = apres ? apres() : false; });
  });
}
function surEnvoi(form, action) {
  form.addEventListener('submit', ev => { ev.preventDefault(); effacerAnnonces(); Promise.resolve().then(action).catch(signaler); });
}

// --- Références (boîtes, règles, état général) ---------------------------------------------
async function chargerReferences() {
  const [b, r] = await Promise.all([api('boites'), api('regles')]);
  etat.boites = new Map(b.boites.map(x => [x.id, x]));
  etat.teintes = new Map(b.boites.map((x, i) => [x.id, (i % 6) + 1]));
  etat.regles = new Map(r.regles.map(x => [x.id, x]));
  rendreNavigation();
}
async function chargerEtat() {
  const e = await api('etat');
  const morceaux = [accord(e.boites, tx('boîte'), tx('boîtes')), accord(e.messages, 'message', 'messages'), accord(e.regles, tx('règle'), tx('règles'))];
  $('etat-general').textContent = morceaux.join(' · ') + (e.demo ? tx(' · Démonstration : données fictives') : '');
  $('assistant-etat').textContent = e.ia_active ? tx('Branché') : tx('Non branché');
  // Ce Python n'a aucune autorité de certification : bandeau, avec le texte du serveur.
  const certificats = e.certificats && typeof e.certificats === 'object' ? e.certificats : null;
  const sansAutorites = Boolean(certificats && certificats.etat === 'absentes');
  $('bandeau-certificats').hidden = !sansAutorites;
  $('bandeau-certificats').textContent = sansAutorites ? txNombres(String(certificats.texte || '')) || (tx('Aucune autorité de certification : ')
    + tx('les connexions aux vrais serveurs seront refusées.')) : '';
  $('reglages-donnees').textContent = tx('Luz Mail garde ') + accord(e.messages, 'message', 'messages') + tx(' de ') +
    accord(e.boites, tx('boîte'), tx('boîtes')) + tx(' et ') + accord(e.regles, tx('règle'), tx('règles')) + tx(' sur cet ordinateur.') +
    (e.demo ? tx(' Ce sont des données de démonstration.') : '');
  return e;
}

// --- Colonne 1 : boîtes et dossiers -----------------------------------------------------------
function entreeNav(parent, texte, nonLus, classe) {
  const b = bouton(parent, null, 'entree' + (classe ? ' ' + classe : ''));
  return {b, nom: () => { el(b, 'span', texte, 'nav-nom'); if (nonLus) el(b, 'span', nonLus, 'compte'); }};
}
function rendreNavigation() {
  const ul = vider($('nav-boites'));
  let total = 0;
  const surCourrier = vueCourante() === 'boite';
  for (const b of etat.boites.values()) {
    total += b.non_lus || 0;
    const li = el(ul, 'li');
    const ligne = el(li, 'div', null, 'ligne-boite');
    const ouvert = !etat.replies.has(b.id);
    const replier = bouton(ligne, null, 'bouton-icone replier');
    replier.appendChild(icone('chevron'));
    replier.setAttribute('aria-expanded', String(ouvert));
    replier.setAttribute('aria-label', (ouvert ? tx('Masquer') : tx('Afficher')) + tx(' les dossiers de ') + b.nom_affiche);
    replier.addEventListener('click', () => {
      if (etat.replies.has(b.id)) etat.replies.delete(b.id); else etat.replies.add(b.id);
      focusReplier = b.id;
      rendreNavigation();
    });
    if (focusReplier === b.id) { focusReplier = null; replier.focus(); }
    const e = entreeNav(ligne, b.nom_affiche, b.non_lus);
    el(e.b, 'span', null, 'pastille-boite ' + teinte(b.id));
    e.nom();
    e.b.title = b.adresse || b.nom_affiche;
    if (surCourrier && etat.boite === b.id && !etat.dossier) e.b.setAttribute('aria-current', 'true');
    surClic(e.b, () => choisirBoite(b.id, ''));
    const sous = el(li, 'ul');
    sous.hidden = !ouvert;
    // Les dossiers vides vont sous « Autres dossiers (N) », ouvert s'il contient le dossier affiché.
    // un dossier né d'un libellé reporté par Luz Mail double l'étiquette : pas montré
    const montres = (b.dossiers || []).filter(d => !d.masque);
    const vides = montres.filter(d => !d.messages && d.role !== 'reception');
    const autresOuverts = etat.autresOuverts.has(b.id) || vides.some(d => d.nom === etat.dossier && etat.boite === b.id);
    let sousAutres = null;
    for (const d of montres) {
      let parent = sous;
      if (vides.includes(d)) {
        if (!sousAutres) {
          const li = el(sous, 'li');
          const t = bouton(li, tx('Autres dossiers (') + vides.length + ')', 'entree dossier autres-dossiers');
          t.setAttribute('aria-expanded', String(autresOuverts));
          t.addEventListener('click', () => {
            if (etat.autresOuverts.has(b.id)) etat.autresOuverts.delete(b.id); else etat.autresOuverts.add(b.id);
            rendreNavigation();
          });
          sousAutres = el(li, 'ul');
          sousAutres.hidden = !autresOuverts;
        }
        parent = sousAutres;
      }
      const sugg = estSuggestions(d.nom);     // « Suggestions de suppression (N) » : N = messages du dossier
      const affiche = nomDossier(d.nom, b.id);
      const f = entreeNav(el(parent, 'li'), sugg ? d.nom + ' (' + (d.messages || 0) + ')' : affiche, sugg ? 0 : d.non_lus, 'dossier');
      f.b.appendChild(icone(d.role === 'archive' || /archive/i.test(d.nom) ? 'archive' : 'dossier'));
      f.nom();
      if (affiche !== d.nom) f.b.title = d.nom;
      if (surCourrier && etat.boite === b.id && etat.dossier === d.nom) f.b.setAttribute('aria-current', 'true');
      surClic(f.b, () => choisirBoite(b.id, d.nom));
    }
  }
  $('compte-non-lus').textContent = total ? String(total) : '';
}
async function choisirBoite(boite, dossier) {
  etat.boite = boite; etat.dossier = dossier; etat.decalage = 0; etat.curseur = -1;
  etat.selection.clear();
  $('cadre').dataset.colonne = 'liste';
  if (location.hash !== '#boite') { location.hash = '#boite'; return; }
  rendreNavigation();
  marquerNav('boite');
  await chargerMessages();
}

// --- Colonne 2 : liste ------------------------------------------------------------------------
function remplirSelect(select, valeurs, premier) {
  const choisi = select.value;
  vider(select);
  el(select, 'option', premier).value = '';
  for (const [v, t] of valeurs) el(select, 'option', t).value = v;
  if ([...select.options].some(o => o.value === choisi)) select.value = choisi;
}
async function chargerFiltres() {
  const e = await api('etiquettes');
  remplirSelect($('filtre-etiquette'), e.etiquettes.map(x => [x.nom, x.nom + ' (' + x.messages + ')']), tx('Étiquettes'));
}
function titreListe() {
  if (!etat.boite) return tx('Boîte unifiée');
  return nomBoite(etat.boite) + (etat.dossier ? ' · ' + nomDossier(etat.dossier, etat.boite) : '');
}
async function chargerMessages() {
  const p = new URLSearchParams({limite: String(PAGE), decalage: String(etat.decalage), tri: $('tri-liste').value || 'date_desc'});
  if (etat.boite) p.set('boite', etat.boite);
  if (etat.dossier) p.set('dossier', etat.dossier);
  if ($('filtre-etiquette').value) p.set('etiquette', $('filtre-etiquette').value);
  if (etat.nonLus) p.set('non_lus', '1');
  const q = $('recherche').value.trim();
  if (q) p.set('texte', q);
  const tour = ++tourListe;
  const r = await api('messages', {requete: p.toString()});
  if (tour !== tourListe) return;
  for (const m of r.messages) etat.messages.set(m.id, Object.assign({}, etat.messages.get(m.id) || {}, m));
  etat.liste = r.messages.map(m => m.id);
  etat.total = r.total;
  if (etat.curseur >= etat.liste.length) etat.curseur = etat.liste.length - 1;
  $('titre-liste').textContent = titreListe();
  $('boite-compte').textContent = accord(r.total, 'message', 'messages');
  const filtre = !!(q || etat.nonLus || $('filtre-etiquette').value);
  rendreListe(r.messages, filtre);
  const fin = etat.decalage + r.messages.length;
  $('pagination-texte').textContent = r.total ? (etat.decalage + 1) + '–' + fin + tx(' sur ') + r.total : '';
  $('page-precedente').disabled = etat.decalage === 0;
  $('page-suivante').disabled = fin >= r.total;
  $('pied-messages').textContent = '';
  majSelection();
}
function rendreListe(messages, filtre) {
  const suggestions = estSuggestions(etat.dossier);
  $('bandeau-suggestions').hidden = !suggestions;
  $('groupe-remettre').hidden = !suggestions;
  const ul = vider($('liste-messages'));
  etat.lignes = new Map();
  if (!messages.length) {
    const li = el(ul, 'li', null, 'vide-liste');
    const v = el(li, 'div', null, 'vide');
    const [titre, conseil] = filtre ? [tx('Aucun message ne correspond'), tx('Changez la recherche ou retirez un filtre.')]
      : suggestions ? [tx('Aucune suggestion de suppression'), tx('Les messages que vous proposez à la suppression arrivent ici.')]
        : etat.dossier ? [tx('Ce dossier est vide'), ''] : [tx('Aucun message ici'), tx('Relevez vos boîtes pour voir les derniers messages.')];
    el(v, 'strong', titre);
    if (conseil) el(v, 'span', conseil);
    if (!filtre && !etat.dossier) {                       // un vrai bouton, en plus de l'icône
      const b = el(v, 'button', tx('Relever')); b.type = 'button';
      surClic(b, () => releverSurClic(b));
    }
    return;
  }
  const plusieurs = !etat.boite && etat.boites.size > 1;
  messages.forEach((m, i) => {
    const li = el(ul, 'li', null, 'ligne' + (m.lu ? '' : ' non-lu'));
    li.dataset.id = m.id;
    etat.lignes.set(m.id, li);
    const c = el(li, 'input');
    c.type = 'checkbox'; c.checked = etat.selection.has(m.id);
    c.setAttribute('aria-label', tx('Sélectionner « ') + (m.objet || tx('(sans objet)')) + tx(' »'));
    c.addEventListener('change', () => { basculerSelection(m.id, c.checked); });
    const point = el(li, 'span', null, 'point-non-lu');
    if (!m.lu) el(point, 'span', tx('Non lu'), 'masque');
    const corps = bouton(li, null, 'ligne-corps');
    li.corps = corps;
    corps.title = m.expediteur + ' — ' + (m.objet || tx('(sans objet)'));
    const n1 = el(corps, 'span', null, 'niveau-1');
    el(n1, 'span', m.expediteur, 'expediteur');
    const marques = el(n1, 'span', null, 'marques');
    if (m.drapeau) { const d = marques.appendChild(icone('drapeau')); d.classList.add('drapeau'); el(marques, 'span', tx('Drapeau'), 'masque'); }
    if (m.pieces_jointes && m.pieces_jointes.length) {
      marques.appendChild(icone('trombone'));
      el(marques, 'span', accord(m.pieces_jointes.length, tx('pièce jointe'), tx('pièces jointes')), 'masque');
    }
    el(n1, 'span', date(m.date_envoi, true), 'ligne-date');
    const t = el(el(corps, 'span', null, 'niveau-2'), 'span', null, 'texte-ligne');
    el(t, 'span', m.objet || tx('(sans objet)'), 'objet');
    if (m.extrait) el(t, 'span', ' — ' + m.extrait, 'extrait');
    const n3 = el(corps, 'span', null, 'niveau-3');
    if (plusieurs) {
      const bb = el(n3, 'span', null, 'badge-boite');
      el(bb, 'span', null, 'pastille-boite ' + teinte(m.boite));
      el(bb, 'span', nomBoite(m.boite) + (m.dossier && m.dossier !== 'INBOX' ? ' · ' + nomDossier(m.dossier, m.boite) : ''));
    }
    if (m.archive) el(n3, 'span', tx('Archivé'), 'etiquette');
    if (suggestions) {             // un bouton par message, sans identifiant HTML (classe + data-message)
      const r = bouton(li, tx('Remettre en place'), 'bouton-outil remettre-ligne');
      r.dataset.message = m.id;
      r.setAttribute('aria-label', tx('Remettre en place « ') + (m.objet || tx('(sans objet)')) + tx(' »'));
      surClicUnique(r, () => preparerGroupe('remettre_en_place', [m.id], null, true));
    }
    for (const e of m.etiquettes || []) el(n3, 'span', e, 'etiquette');
    surClic(corps, () => { etat.curseur = i; return ouvrirMessage(m.id, true); });
  });
  marquerLignes();
}
function marquerLignes() {
  etat.liste.forEach((id, i) => {
    const li = etat.lignes.get(id);
    if (!li) return;
    for (const [classe, oui] of [['choisi', id === etat.messageOuvert], ['coche', etat.selection.has(id)], ['curseur', i === etat.curseur]]) {
      if (oui) li.classList.add(classe); else li.classList.remove(classe);
    }
  });
}
function basculerSelection(id, oui) {
  if (oui) etat.selection.add(id); else etat.selection.delete(id);
  const li = etat.lignes.get(id);
  if (li && li.firstChild) li.firstChild.checked = oui;
  majSelection();
}
function majSelection() {
  const n = etat.selection.size;
  $('barre-groupe').hidden = n === 0;
  if (n === 0 && (!etat.groupe || etat.groupe.zone !== 'lecture')) { $('confirmation-groupe').hidden = true; etat.groupe = null; }
  $('compte-selection').textContent = accord(n, tx('message sélectionné'), tx('messages sélectionnés'));
  $('selection-tout').checked = etat.liste.length > 0 && etat.liste.every(id => etat.selection.has(id));
  marquerLignes();
}
function viderSelection() {
  etat.selection.clear();
  for (const li of etat.lignes.values()) if (li.firstChild) li.firstChild.checked = false;
  majSelection();
}

// Actions sur une sélection : aperçu (rien n'est modifié), confirmation, puis application ; annulable.
function libelleGroupe(action, etiquette) { return libelleAction(action === 'etiqueter' ? 'etiqueter' : action, {etiquette}); }
// L'aperçu d'une action lancée depuis la lecture s'affiche DANS le volet de lecture ;
// celle d'une sélection, au-dessus de la liste. Un seul aperçu ouvert à la fois.
function fermerConfirmations() { $('confirmation-groupe').hidden = true; $('confirmation-lecture').hidden = true; }
function montrerConfirmation(zone, texte) {
  const lecture = zone === 'lecture';
  $(lecture ? 'confirmation-lecture-texte' : 'confirmation-texte').textContent = texte;
  $('confirmation-groupe').hidden = lecture;
  $('confirmation-lecture').hidden = !lecture;
  $(lecture ? 'confirmer-lecture' : 'confirmer-groupe').focus();
}
function roleDossier(m) {
  const b = etat.boites && etat.boites.get ? etat.boites.get(m.boite) : null;
  const d = b && (b.dossiers || []).find(x => x.nom === m.dossier);
  return d ? d.role : 'autre';
}
async function preparerCorbeille(ids, zone) {
  const a = await api('corbeilleApercu', {corps: {messages: ids}});
  if (!a.jeton || !a.nombre) { informer(tx('Rien à mettre à la corbeille : déjà dans la corbeille ou les indésirables, ou relève attendue.')); return; }
  etat.groupe = {apercu: a, action: 'corbeille', zone, ids, lecture: zone === 'lecture' ? ids[0] : null};
  montrerConfirmation(zone, a.phrase);
}
async function appliquerCorbeille(g) {
  let b;
  try {
    b = await api('corbeilleExecuter', {corps: {messages: g.ids, jeton: g.apercu.jeton, empreinte: g.apercu.empreinte}});
  } catch (e) {
    // `apercu_perime` est la clé de l'envoi ; la corbeille a sa propre phrase
    if (e instanceof ErreurApi && e.code === 'apercu_perime') throw new ErreurApi('corbeille_perimee', e.statut, e.detail);
    throw e;
  }
  etat.groupe = null;
  fermerConfirmations();
  if (g.zone !== 'lecture') viderSelection();
  await rafraichirBoite();
  const n = b.deplaces.length;
  informer(bilanApplication(b, accord(n, tx('message mis à la corbeille'), tx('messages mis à la corbeille'))) + '.' + texteARapprocher(b)
    + (n ? tx(' « Remettre en place » ') + (n < 2 ? tx('le ramène tant qu’il y est.') : tx('les ramène tant qu’ils y sont.')) : ''));
}
async function preparerGroupe(action, ids, etiquette, direct, zone) {
  const corps = {messages: ids, action};
  if (etiquette) corps.etiquette = etiquette;
  const a = await api('groupe', {corps});
  const n = a.messages_touches || 0;
  const ecartes = (a.ecartes || []).length;
  if (ecartes && !a.operations.length) {
    // sans trace de suggestion, rien n'est déplacé (jamais vers la réception)
    informer(tx('Rien n’est remis en place : ') + accord(ecartes, tx('message n’a'), tx('messages n’ont')) + tx(' pas été rangé par Luz Mail.'));
    return;
  }
  if (!a.jeton || !a.operations.length) {
    informer(libelleGroupe(action, etiquette) + tx(' : rien à changer, ') + (ids.length < 2 ? tx('le message est') : tx('les messages sont')) + tx(' déjà dans cet état.'));
    return;
  }
  // suggérer et remettre en place passent toujours par l'aperçu, même pour un seul message
  const avecApercu = action === 'suggerer_suppression' || action === 'remettre_en_place';
  if (direct && !avecApercu && !a.avertissement && n <= PASSE_MAX) { await appliquerGroupe(a, action, etiquette); return; }
  etat.groupe = {apercu: a, action, etiquette, zone, lecture: zone === 'lecture' ? ids[0] : null};
  const deja = ids.length - n - ecartes;
  const au_dela = Math.max(0, a.operations.length - PASSE_MAX);
  montrerConfirmation(zone, (action === 'suggerer_suppression'
    ? accord(n - au_dela, tx('message ira'), tx('messages iront')) + tx(' dans « ') + nomSuggestions(a) + tx(' »')
    : libelleGroupe(action, etiquette) + ' : ' + accord(n - au_dela, tx('message changera'), tx('messages changeront'))) +
    (deja > 0 ? ' (' + accord(deja, tx('déjà dans cet état'), tx('déjà dans cet état')) + ')' : '') +
    (ecartes ? ' (' + accord(ecartes, tx('laissé sans trace de suggestion'), tx('laissés sans trace de suggestion')) + ')' : '') +
    (au_dela ? tx(' (trente au plus à la fois : ') + accord(au_dela, tx('laissé pour plus tard'), tx('laissés pour plus tard')) + ')' : '') + '.' +
    texteLibelles(a) +
    (a.avertissement === 'dossier_suggestions_preexistant' ? tx(' Un dossier « ') + nomSuggestions(a) + tx(' » existait déjà sur cette boîte : « Confirmer » l’adopte.') : ''));
}
const MOTIFS_LIBELLE = {nom_refuse: tx('nom réservé ou non conforme'),
  etiquette_neuve: tx('étiquette non choisie par vous'), proposition_assistant: tx('proposition de l’assistant')};
function texteLibelles(a) {
  const l = a && a.libelles;
  if (!l) return '';
  return l.reportes.map(x => ' ' + (x.signe === '+' ? tx('+ libellé ') : tx('− libellé ')) + x.etiquette + tx(' dans votre messagerie.')).join('') +
    l.non_reportes.map(x => tx(' Libellé non reporté : ') + (MOTIFS_LIBELLE[x.motif] || x.motif) + ' (' + x.etiquette + ').').join('');
}
const PASSE_MAX = 30;   // le serveur refuse au-delà
// Résultat d'une application : ce qui est fait, puis ce qui ne l'est pas et pourquoi.
function bilanApplication(b, faits) {
  const morceaux = [faits || accord(b.appliquees, tx('message modifié'), tx('messages modifiés'))];
  const conflits = (b.conflits || []).length, autres = autresEchecs(b), echecs = autres.length;
  if (conflits) morceaux.push(accord(conflits, tx('laissé tel quel car il avait changé'), tx('laissés tels quels car ils avaient changé')));
  if (echecs) morceaux.push(accord(echecs, tx('refusé par le serveur'), tx('refusés par le serveur')) + raisonsRefus(autres));
  if (refusLibelles(b)) morceaux.push(refusLibelles(b));
  return morceaux.join(', ');
}
const RESULTATS_GROUPE = {
  suggerer_suppression: (n, a) => accord(n, tx('message rangé'), tx('messages rangés')) + tx(' dans « ') + nomSuggestions(a) + tx(' »'),
  remettre_en_place: n => accord(n, tx('message remis en place'), tx('messages remis en place')),
};
async function appliquerGroupe(a, action, etiquette) {
  const corps = {jeton: a.jeton, empreinte: a.empreinte, decochees: a.operations.filter(o => o.rang > PASSE_MAX).map(o => o.rang)};
  if (a.avertissement === 'dossier_suggestions_preexistant') corps.adopter_dossier_suggestions = true;   // vu dans l'aperçu, « Confirmer » cliqué
  const b = await api('appliquer', {id: a.passe, corps});
  const court = RESULTATS_GROUPE[action];
  const texte = court ? bilanApplication(b, court(b.appliquees, a)) : libelleGroupe(action, etiquette) + ' : ' + bilanApplication(b);
  etat.groupe = null;
  fermerConfirmations();
  viderSelection();
  await rafraichirBoite();
  informer(texte + '.' + texteARapprocher(b));
  etat.annulable = a.passe;
  $('info-annuler').hidden = false;
}
for (const [id, action] of Object.entries(GROUPES)) {
  surClicUnique($(id), () => preparerGroupe(action, [...etat.selection]));
}
surEnvoi($('form-etiquette-groupe'), () => {
  const nom = $('etiquette-groupe').value.trim();
  if (!nom) { $('etiquette-groupe').focus(); return null; }
  return preparerGroupe('etiqueter', [...etat.selection], nom);
});
async function confirmerApercu() {
  const g = etat.groupe;
  if (!g) return;
  if (g.action === 'corbeille') { await appliquerCorbeille(g); return; }
  $('etiquette-groupe').value = '';
  await appliquerGroupe(g.apercu, g.action, g.etiquette);
}
function renoncerApercu() { etat.groupe = null; fermerConfirmations(); informer(tx('Rien n’a été modifié.')); }
surClicUnique($('confirmer-groupe'), confirmerApercu);
surClicUnique($('confirmer-lecture'), confirmerApercu);
surClic($('renoncer-groupe'), renoncerApercu);
surClic($('renoncer-lecture'), renoncerApercu);
surClicUnique($('groupe-corbeille'), () => preparerCorbeille([...etat.selection], 'liste'));
surClic($('vider-selection'), viderSelection);
$('selection-tout').addEventListener('change', () => {
  for (const id of etat.liste) {
    if ($('selection-tout').checked) etat.selection.add(id); else etat.selection.delete(id);
  }
  for (const [id, li] of etat.lignes) if (li.firstChild) li.firstChild.checked = etat.selection.has(id);
  majSelection();
});
// « Annuler » après une action : aperçu de l'annulation puis annulation, sur ce seul clic.
// Deux clics, comme partout — la boîte de dialogue montre ce qui sera défait, puis le résultat.
$('info-annuler').addEventListener('click', () => {
  const passe = etat.annulable;
  effacerAnnonces();
  if (!passe) return;
  demanderAnnulation(passe).catch(signaler);
});

// --- Colonne 3 : lecture ----------------------------------------------------------------------
async function ouvrirMessage(id, montrer) {
  const tour = ++tourLecture;
  const m = await api('message', {id});
  if (tour !== tourLecture) return;
  etat.messages.set(m.id, Object.assign({}, etat.messages.get(m.id) || {}, m));
  etat.messageOuvert = m.id;
  const i = etat.liste.indexOf(m.id);
  if (i >= 0) etat.curseur = i;
  rendreLecture(m);
  marquerLignes();
  if (montrer) { $('cadre').dataset.colonne = 'lecture'; $('lecteur-objet').focus(); }
}
function rendreLecture(m) {
  $('lecteur-vide').hidden = true;
  $('lecteur-message').hidden = false;
  $('lecteur-objet').textContent = m.objet || tx('(sans objet)');
  const etats = vider($('lecteur-etats'));
  if (!m.lu) el(etats, 'li', tx('Non lu'), 'fort');
  if (m.drapeau) el(etats, 'li', tx('Drapeau'));
  if (m.archive) el(etats, 'li', tx('Archivé'));
  if (m.brouillon_prepare) el(etats, 'li', tx('Brouillon de réponse préparé, jamais envoyé'));
  const av = $('lecteur-avatar');
  av.textContent = initiale(m.expediteur);
  av.className = 'avatar ' + teinte(m.boite);
  $('lecteur-expediteur').textContent = m.expediteur || '';
  $('lecteur-expediteur').title = m.expediteur || '';
  const pour = (m.destinataires || []).join(', ');
  $('lecteur-destinataires').textContent = pour ? tx('À ') + pour : '';
  $('lecteur-destinataires').title = pour;
  $('lecteur-date').textContent = date(m.date_envoi);
  const dl = vider($('lecteur-fiche'));
  const ligne = (t, v) => { if (v) { el(dl, 'dt', t); el(dl, 'dd', v); } };
  ligne(tx('Boîte'), nomBoite(m.boite) + ' · ' + nomDossier(m.dossier, m.boite));
  if (m.liste_id) ligne(tx('Liste de diffusion'), m.liste_id);
  const pieces = vider($('lecteur-pieces'));
  for (const p of m.pieces_jointes || []) {
    const li = el(pieces, 'li');
    li.appendChild(icone('trombone'));
    el(li, 'span', p.nom, 'nom-piece');
    el(li, 'span', taille(p.taille), 'doux petit');
    li.title = tx('Pièce jointe jamais ouverte par Luz Mail');
  }
  if ((m.pieces_jointes || []).length) el(pieces, 'li', tx('Jamais ouvertes par Luz Mail'), 'doux petit');
  // Le texte reçu : du texte, rien d'autre.
  $('lecteur-texte').textContent = m.contenu_tiers ? m.contenu_tiers.texte : '';
  const ul = vider($('lecteur-etiquettes'));
  if (!(m.etiquettes || []).length) el(ul, 'li', tx('Aucune étiquette'), 'doux');
  for (const e of m.etiquettes || []) {
    const li = el(ul, 'li');
    el(li, 'span', e, 'etiquette');
    const b = bouton(li, null, 'bouton-icone petit-bouton');
    b.appendChild(icone('fermer'));
    b.setAttribute('aria-label', tx('Retirer l’étiquette ') + e);
    b.title = tx('Retirer l’étiquette');
    surClic(b, async () => {
      await api('etiqueter', {id: m.id, corps: {etiquette: e, retirer: true}});
      await rafraichirBoite();
      informer(tx('Étiquette « ') + e + tx(' » retirée.'));
    });
  }
  $('lecteur-lu-texte').textContent = m.lu ? tx('Marquer comme non lu') : tx('Marquer comme lu');
  $('lecteur-archiver').disabled = !!m.archive;
  // un aperçu ouvert dans la lecture ne survit pas au passage à un AUTRE message (il porterait sur le précédent)
  if (etat.groupe && etat.groupe.zone === 'lecture' && etat.groupe.lecture !== m.id) { etat.groupe = null; fermerConfirmations(); }
  const role = roleDossier(m);
  const horsCourant = role === 'corbeille' || role === 'indesirables';
  $('lecteur-suggerer').hidden = estSuggestions(m.dossier) || horsCourant;
  $('lecteur-corbeille').hidden = horsCourant;
  $('lecteur-remettre').hidden = !estSuggestions(m.dossier) && role !== 'corbeille';
  $('lecteur-precedent').disabled = etat.curseur <= 0;
  $('lecteur-suivant').disabled = etat.curseur < 0 || etat.curseur >= etat.liste.length - 1;
}
function fermerLecture() {
  etat.messageOuvert = null;
  $('lecteur-vide').hidden = false;
  $('lecteur-message').hidden = true;
}
function introuvable(e) { return Boolean(e && (e.code === 'message_inconnu' || e.statut === 404)); }
async function rafraichirBoite() {
  await chargerReferences();
  await chargerFiltres();
  await chargerMessages();
  if (etat.messageOuvert) {
    const id = etat.messageOuvert;
    await ouvrirMessage(id, false).catch(e => { if (introuvable(e)) fermerLecture(); else throw e; });
  }
  await chargerEtat();
}
surClicUnique($('lecteur-lu'), () => {
  const m = etat.messages.get(etat.messageOuvert);
  if (m) return preparerGroupe(m.lu ? 'marquer_non_lu' : 'marquer_lu', [m.id], null, true);
  return null;
});
surClicUnique($('lecteur-repondre'), async () => {
  if (!etat.messageOuvert) return;
  const r = await api('brouillonRepondre', {corps: {message: etat.messageOuvert}});
  etat.brouillonOuvert = r.brouillon.id;
  location.hash = '#brouillons';
});
surClicUnique($('lecteur-archiver'), () => etat.messageOuvert ? preparerGroupe('archiver', [etat.messageOuvert], null, true) : null,
  () => { const m = etat.messages.get(etat.messageOuvert); return !!(m && m.archive); });
surClicUnique($('lecteur-suggerer'), () => etat.messageOuvert ? preparerGroupe('suggerer_suppression', [etat.messageOuvert], null, true, 'lecture') : null);
surClicUnique($('lecteur-remettre'), () => etat.messageOuvert ? preparerGroupe('remettre_en_place', [etat.messageOuvert], null, true, 'lecture') : null);
surClicUnique($('lecteur-corbeille'), () => etat.messageOuvert ? preparerCorbeille([etat.messageOuvert], 'lecture') : null);
$('lecteur-etiqueter').addEventListener('click', () => $('nouvelle-etiquette').focus());
surClic($('lecteur-precedent'), () => deplacer(-1));
surClic($('lecteur-suivant'), () => deplacer(1));
surClic($('retour-liste'), () => revenirListe());
surEnvoi($('form-etiquette'), async () => {
  const nom = $('nouvelle-etiquette').value.trim();
  if (!nom || !etat.messageOuvert) return;
  await api('etiqueter', {id: etat.messageOuvert, corps: {etiquette: nom}});
  $('nouvelle-etiquette').value = '';
  await rafraichirBoite();
  informer(tx('Étiquette « ') + nom + tx(' » ajoutée.'));
});
function revenirListe() {
  $('cadre').dataset.colonne = 'liste';
  const li = etat.lignes.get(etat.messageOuvert);
  const cible = li && (li.corps || li.lastChild);
  if (cible && cible.focus) cible.focus();
}
async function deplacer(pas) {
  if (!etat.liste.length) return;
  const i = Math.max(0, Math.min(etat.liste.length - 1, (etat.curseur < 0 ? (pas > 0 ? -1 : etat.liste.length) : etat.curseur) + pas));
  etat.curseur = i;
  marquerLignes();
  await ouvrirMessage(etat.liste[i], false);
}

// --- Barre de la liste : recherche, filtres, tri, affichage, pages -------------------------------
function relireListe() { etat.decalage = 0; etat.curseur = -1; return chargerMessages(); }
surEnvoi($('filtres'), relireListe);
// Recherche pendant la frappe, une requête 300 ms après la dernière touche ; Entrée reste valable.
let minuterieRecherche = null;
$('recherche').addEventListener('input', () => {
  clearTimeout(minuterieRecherche);
  minuterieRecherche = setTimeout(() => { minuterieRecherche = null; effacerAnnonces(); relireListe().catch(signaler); }, 300);
});
for (const id of ['filtre-etiquette', 'tri-liste']) {
  $(id).addEventListener('change', () => { effacerAnnonces(); relireListe().catch(signaler); });
}
surClic($('filtre-non-lus'), () => {
  etat.nonLus = !etat.nonLus;
  $('filtre-non-lus').setAttribute('aria-pressed', String(etat.nonLus));
  return relireListe();
});
surClic($('effacer-filtres'), () => {
  $('filtre-etiquette').value = ''; $('recherche').value = ''; $('tri-liste').value = 'date_desc';
  etat.nonLus = false; $('filtre-non-lus').setAttribute('aria-pressed', 'false');
  $('menu-affichage').open = false;
  return relireListe();
});
surClic($('page-precedente'), () => { etat.decalage = Math.max(0, etat.decalage - PAGE); etat.curseur = -1; return chargerMessages(); });
surClic($('page-suivante'), () => { etat.decalage += PAGE; etat.curseur = -1; return chargerMessages(); });
// Relève demandée par un clic (icône, bouton de l'état vide, écran Boîtes) : `boite` = une seule boîte, sinon toutes ;
// `dire` = ids des boîtes dont on dit aussi le succès (écran Boîtes : résultat par boîte).
function texteReleve(r, dire) {
  const nom = id => (etat.boites.get(id) || {}).nom_affiche || tx('Boîte');
  const erreurs = (r.erreurs || []).length;
  // chaque boîte en erreur, nommée, avec son motif en clair (texte du serveur)
  const niveauBoite = (r.erreurs || []).filter(x => x.detail && !x.dossier && x.uid === undefined);
  const motifs = niveauBoite.map(x => nom(x.boite) + ' : ' + tx(String(x.detail)).replace(/\.$/, ''));
  // chaque dossier en échec, nommé, avec son motif en clair (liste fermée du serveur)
  for (const x of (r.erreurs || []).filter(x => x.dossier && x.detail)) {
    motifs.push(tx('Dossier « ') + x.dossier + tx(' » : ') + tx(String(x.detail)).replace(/\.$/, ''));
  }
  const enErreur = new Set((r.erreurs || []).map(x => x.boite));
  if (r.arretee) {
    const entier = v => (Number.isInteger(v) && v >= 0 ? v : null);
    const faits = entier(r.dossiers_faits), total = entier(r.dossiers_total);
    return tx('Relève arrêtée : ') + (faits !== null && total ? accord(faits, tx('dossier fait'), tx('dossiers faits')) + tx(' sur ') + total + ', ' : '') +
      accord(entier(r.nouveaux) || 0, tx('message reçu'), tx('messages reçus')) + (motifs.length ? ' ; ' + motifs.join(' ; ') : '') + tx('. Relancez pour finir.');
  }
  const reussies = (dire || []).filter(id => !enErreur.has(id)).map(id => nom(id) + tx(' : relevée'));
  return tx('Relève terminée : ') + accord(r.nouveaux, tx('nouveau message'), tx('nouveaux messages')) + tx(' dans ') +
    accord(r.boites, tx('boîte'), tx('boîtes')) + (erreurs ? ' ; ' + accord(erreurs, tx('élément n’a pas pu être relevé'), tx('éléments n’ont pas pu être relevés')) : '') +
    ((r.erreurs || []).some(x => x.erreur === 'MotDePasseAttendu') ? tx(' ; mot de passe attendu : saisissez-le dans l’écran Boîtes') : '') +
    (reussies.length ? ' ; ' + reussies.join(' ; ') : '') + (motifs.length ? ' ; ' + motifs.join(' ; ') : '') +
    (r.illisibles ? ' ; ' + accord(r.illisibles, tx('message illisible laissé de côté'), tx('messages illisibles laissés de côté')) : '') + '.';
}
// La relève tourne à part sur le serveur : la page suit son état et peut l'arrêter.
let releveSuivie = false;
function texteAvancement(e) {
  if (!e.dossier) return tx('Relève en cours…');
  return tx('Relève en cours : ') + nomDossier(e.dossier, e.boite || undefined) + ', ' +
    accord(e.recus || 0, tx('message reçu'), tx('messages reçus')) + ' (' + accord(e.dossiers_faits || 0, tx('dossier'), tx('dossiers')) +
    tx(' sur ') + (e.dossiers_total || 0) + ')';
}
async function suivreReleve() {
  $('releve-arreter').disabled = false;
  $('releve-arreter').hidden = false;
  try {
    for (;;) {
      const e = await api('releveEtat');
      if (e.etat !== 'en_cours') {
        const r = e.resultat || {boites: 0, nouveaux: 0, erreurs: []};
        return r.arretee ? Object.assign({dossiers_faits: e.dossiers_faits, dossiers_total: e.dossiers_total}, r) : r;
      }
      $('attente').textContent = texteAvancement(e);
      await new Promise(r => setTimeout(r, Number(window.LUZ_SUIVI_MS) || 1000));
    }
  } finally { $('releve-arreter').hidden = true; }
}
async function releverSurClic(bouton, boite, dire) {
  if (releveSuivie) return;
  releveSuivie = true;
  if (bouton) bouton.disabled = true;
  const finir = commencerAttente('releve');
  let r;
  try {
    try { await api('releve', {corps: boite ? {boite} : {}, attente: false}); } catch (e) {
      if (!(e instanceof ErreurApi) || e.statut !== 409) throw e;
    }
    r = await suivreReleve();
  } finally { finir(); releveSuivie = false; if (bouton) bouton.disabled = false; }
  await rafraichirBoite();
  if (dire) await rafraichirBoites();
  informer(texteReleve(r, dire));
}
surClic($('releve-arreter'), async () => {
  $('releve-arreter').disabled = true;
  await api('releveArreter', {corps: {}});
});
surClic($('relever'), () => releverSurClic($('relever')));
// Affichage de la liste (densité, aperçu) : gardé dans cette fenêtre, réglable ici et dans Réglages.
function poserAffichage(densite, apercu) {
  const d = densite === 'compacte' ? 'compacte' : 'confortable';
  $('liste-messages').dataset.densite = d;
  $('liste-messages').dataset.apercu = apercu ? 'oui' : 'non';
  for (const nom of ['densite', 'densite-reglage']) {
    for (const r of document.querySelectorAll('input[name="' + nom + '"]')) r.checked = r.value === d;
  }
  $('afficher-apercu').checked = !!apercu;
  $('reglage-apercu').checked = !!apercu;
  memoire('luz-mail-affichage', d + (apercu ? ':apercu' : ':sans'));
}
function lireAffichage() {
  const v = memoire('luz-mail-affichage') || 'confortable:apercu';
  poserAffichage(v.split(':')[0], v.split(':')[1] !== 'sans');
}
for (const nom of ['densite', 'densite-reglage']) {
  for (const r of document.querySelectorAll('input[name="' + nom + '"]')) {
    r.addEventListener('change', () => poserAffichage(r.value, $('afficher-apercu').checked));
  }
}
for (const id of ['afficher-apercu', 'reglage-apercu']) {
  $(id).addEventListener('change', () => poserAffichage($('liste-messages').dataset.densite, $(id).checked));
}
// Largeur de la lecture : 7 paliers (data-largeur), au clavier ou en tirant le séparateur.
function poserLargeur(n) {
  const v = Math.max(1, Math.min(7, Number(n) || 4));
  $('vue-courrier').dataset.largeur = String(v);
  $('separateur').setAttribute('aria-valuenow', String(v));
  memoire('luz-mail-largeur', String(v));
}
$('separateur').addEventListener('keydown', ev => {
  const v = Number($('vue-courrier').dataset.largeur) || 4;
  const n = {ArrowLeft: v + 1, ArrowRight: v - 1, Home: 7, End: 1}[ev.key];
  if (n !== undefined) { ev.preventDefault(); poserLargeur(n); }
});
$('separateur').addEventListener('dblclick', () => poserLargeur(4));
$('separateur').addEventListener('pointerdown', ev => {
  const sep = $('separateur');
  if (sep.setPointerCapture) sep.setPointerCapture(ev.pointerId);
  sep.classList.add('tire');
  const suivre = e => {
    const boite = $('vue-courrier').getBoundingClientRect();
    if (!boite.width) return;
    const part = 100 * (e.clientX - boite.left) / boite.width;
    let meilleur = 0;
    PARTS_LISTE.forEach((p, i) => { if (Math.abs(p - part) < Math.abs(PARTS_LISTE[meilleur] - part)) meilleur = i; });
    poserLargeur(meilleur + 1);
  };
  const finir = () => {
    sep.classList.remove('tire');
    sep.removeEventListener('pointermove', suivre);
    sep.removeEventListener('pointerup', finir);
    sep.removeEventListener('pointercancel', finir);
  };
  sep.addEventListener('pointermove', suivre);
  sep.addEventListener('pointerup', finir);
  sep.addEventListener('pointercancel', finir);
});

// --- Panneau « Activité de l'assistant » : une colonne de plus, qui pousse le contenu ---------------
function basculerActivite(ouvrir) {
  const cadre = $('cadre');
  if (ouvrir) cadre.classList.add('activite-ouverte'); else cadre.classList.remove('activite-ouverte');
  $('activite').hidden = !ouvrir;
  $('basculer-activite').setAttribute('aria-expanded', String(!!ouvrir));
  if (ouvrir) $('fermer-activite').focus(); else $('basculer-activite').focus();
  suivreActivite();
  if (ouvrir) chargerActivite().catch(signaler);
}
$('basculer-activite').addEventListener('click', () => basculerActivite($('activite').hidden));
$('fermer-activite').addEventListener('click', () => basculerActivite(false));
$('ouvrir-activite-assistant').addEventListener('click', () => basculerActivite(true));
$('ouvrir-navigation').addEventListener('click', () => {
  const c = $('cadre');
  c.dataset.colonne = c.dataset.colonne === 'navigation' ? 'liste' : 'navigation';
});

// --- Tris proposés --------------------------------------------------------------------------
function rendreChoixRegles() {
  const ul = vider($('choix-regles'));
  if (!etat.regles.size) { el(ul, 'li', tx('Aucune règle pour l’instant. Créez-en une dans « Règles » pour essayer un tri.'), 'doux'); return; }
  // Seules les règles ACTIVES sont cochées d'office ; les autres restent à cocher pour un essai.
  if (![...etat.regles.values()].some(r => r.statut === 'active')) {
    el(ul, 'li', tx('Aucune règle active : cochez celles que vous voulez essayer.'), 'doux');
  }
  for (const r of etat.regles.values()) {
    const li = el(ul, 'li');
    const l = el(li, 'label');
    const c = el(l, 'input');
    c.type = 'checkbox'; c.checked = r.statut === 'active'; c.value = r.id;
    el(l, 'span', r.nom);
    el(l, 'span', ETATS_REGLE[r.statut] || '', 'statut' + (r.statut === 'active' ? ' actif' : ''));
  }
}
async function messagePour(id) {
  if (!etat.messages.has(id)) {
    try { etat.messages.set(id, await api('message', {id})); } catch (e) { if (introuvable(e)) return null; throw e; }
  }
  return etat.messages.get(id);
}
function titreMessage(m) { return m ? (m.expediteur + ' — ' + (m.objet || tx('(sans objet)'))) : tx('Message introuvable'); }
const casesPlan = new Map();
async function rendrePlan() {
  const plan = etat.plan;
  const zone = vider($('plan-contenu'));
  $('panneau-plan').hidden = !plan;
  if (!plan) return;
  const n = plan.operations.length;
  const gardees = plan.operations.filter(o => etat.cochees.has(o.rang)).length;
  $('plan-resume').textContent = n ? accord(n, tx('changement'), tx('changements')) + tx(' sur ') + accord(plan.messages_touches, 'message', 'messages') +
    ' ; ' + gardees + tx(' sur ') + n + ' ' + (gardees < 2 ? tx('coché') : tx('cochés')) + '.' + texteLibelles(plan) : tx('Aucun message n’est concerné : il n’y a rien à appliquer.');
  $('par-message').setAttribute('aria-pressed', String(etat.presentation === 'message'));
  $('par-regle').setAttribute('aria-pressed', String(etat.presentation === 'regle'));
  const groupes = new Map();
  for (const o of plan.operations) {
    const cle = etat.presentation === 'message' ? o.message_id : o.regle;
    if (!groupes.has(cle)) groupes.set(cle, []);
    groupes.get(cle).push(o);
  }
  for (const [cle, ops] of groupes) {
    const g = el(zone, 'div', null, 'groupe-plan');
    const t = el(g, 'div', null, 'titre-groupe');
    if (etat.presentation === 'message') el(t, 'span', titreMessage(await messagePour(cle)));
    else el(t, 'span', tx('Règle ') + nomRegle(cle));
    el(t, 'span', ' · ' + accord(ops.length, tx('changement'), tx('changements')), 'doux');
    const ul = el(g, 'ul', null, 'operations');
    for (const o of ops) {
      const li = el(ul, 'li', null, etat.cochees.has(o.rang) ? '' : 'decochee');
      const l = el(li, 'label');
      const c = el(l, 'input');
      c.type = 'checkbox'; c.checked = etat.cochees.has(o.rang);
      casesPlan.set(o.rang, c);
      c.addEventListener('change', () => {
        if (c.checked) etat.cochees.add(o.rang); else etat.cochees.delete(o.rang);
        rendrePlan().then(() => { const n = casesPlan.get(o.rang); if (n && n.focus) n.focus(); }).catch(signaler);
      });
      const quoi = el(l, 'span', libelleAction(o.action, o.parametres), 'quoi');
      if (etat.presentation === 'message') el(quoi, 'span', tx(' — règle ') + nomRegle(o.regle), 'doux');
      else el(quoi, 'span', ' — ' + titreMessage(await messagePour(o.message_id)), 'doux');
      el(li, 'span', changement(o.etat_avant, o.etat_apres), 'changement');
    }
  }
  $('appliquer').disabled = !plan.jeton || gardees === 0;
}
surClic($('simuler'), async () => {
  const ids = [...document.querySelectorAll('#choix-regles input:checked')].map(c => c.value);
  if (!ids.length) throw new ErreurApi('aucune_regle', 422);
  const plan = await api('apercu', {corps: {regles: ids}});
  etat.plan = plan;
  etat.cochees = new Set(plan.operations.filter(o => o.rang <= PASSE_MAX).map(o => o.rang));
  await rendrePlan();
  if (plan.operations.length > PASSE_MAX) informer(tx('Trente changements au plus à la fois : les ') + (plan.operations.length - PASSE_MAX) + tx(' suivants sont décochés.'));
});
surClic($('par-message'), () => { etat.presentation = 'message'; return rendrePlan(); });
surClic($('par-regle'), () => { etat.presentation = 'regle'; return rendrePlan(); });
surClic($('appliquer'), async () => {
  const plan = etat.plan;
  if (!plan || !plan.jeton) return;
  const decochees = plan.operations.filter(o => !etat.cochees.has(o.rang)).map(o => o.rang);
  $('appliquer').disabled = true;
  let b;
  try {
    b = await api('appliquer', {id: plan.passe, corps: {jeton: plan.jeton, empreinte: plan.empreinte, decochees}});
  } catch (e) {
    // l'aperçu reste affiché, sauf si son jeton ne peut plus servir : il faut alors simuler de nouveau
    if (e && (e.code === 'plan_perime' || e.code === 'jeton_refuse')) etat.plan = null;
    await rendrePlan();
    throw e;
  }
  etat.plan = null;
  {
    const morceaux = [accord(b.appliquees, tx('changement appliqué'), tx('changements appliqués'))];
    if (b.decochees) morceaux.push(accord(b.decochees, tx('écarté par vous'), tx('écartés par vous')));
    if (b.conflits.length) morceaux.push(accord(b.conflits.length, tx('non fait car le message avait changé'), tx('non faits car les messages avaient changé')));
    const autres = autresEchecs(b);
    if (autres.length) morceaux.push(accord(autres.length, tx('refusé'), tx('refusés')) + raisonsRefus(autres));
    if (refusLibelles(b)) morceaux.push(refusLibelles(b));
    informer(tx('Tri appliqué : ') + morceaux.join(', ') + '.' + texteARapprocher(b) + tx(' « Annuler le dernier tri » le défait.'));
  }
  await rendrePlan();
  await rafraichirBoite();
});
surClic($('annuler-dernier'), async () => {
  const derniere = (await api('passes')).passes.find(p => p.etat === 'appliquee');
  if (!derniere) { informer(tx('Aucun tri appliqué à annuler.')); return; }
  await demanderAnnulation(derniere.id, derniere.appliquee_le);
});
// Annulation d'un tri : la boîte de dialogue montre ce qui reviendra ; le résultat s'affiche en haut de la page.
function ouvrirDialogue(d) { if (d.showModal) { if (!d.open) d.showModal(); } else { d.hidden = false; d.open = true; } }
function fermerDialogue(d) { if (d.close) { if (d.open) d.close(); } else { d.hidden = true; d.open = false; } }
const RETOURS = {archiver: tx('revient dans la Réception'), deplacer: tx('revient dans son dossier d’avant'),
  suggerer_suppression: tx('revient dans son dossier d’avant'), marquer_lu: tx('redevient non lu'),
  drapeau: tx('perd son drapeau'), etiqueter: tx('perd l’étiquette posée')};
function messagesDistincts(operations) { return new Set(operations.map(o => o.message_id)).size; }
async function demanderAnnulation(passe, quand) {
  const a = await api('apercuAnnulation', {id: passe, corps: {}});
  etat.annulation = a;
  const n = messagesDistincts(a.operations);
  const bloques = messagesDistincts(a.operations.filter(o => o.conflit_prevu));
  $('annulation-titre').textContent = tx('Annuler ce tri ?');
  $('annulation-resume').textContent = (n < 2 ? n + tx(' message reviendra où il était.') : n + tx(' messages reviendront où ils étaient.')) +
    (bloques ? ' ' + accord(bloques, tx('a changé depuis et restera tel quel.'), tx('ont changé depuis et resteront tels quels.')) : '');
  const ul = vider($('annulation-operations'));
  const parMessage = new Map();
  for (const o of a.operations) {
    if (!parMessage.has(o.message_id)) parMessage.set(o.message_id, []);
    parMessage.get(o.message_id).push(o);
  }
  for (const [id, ops] of parMessage) {
    const li = el(ul, 'li');
    el(li, 'span', titreMessage(await messagePour(id)), 'quoi');
    const retours = [...new Set(ops.map(o => RETOURS[o.action]).filter(Boolean))];
    if (retours.length) el(li, 'span', retours.join(', '), 'doux');
    if (ops.some(o => o.conflit_prevu)) el(li, 'span', tx('Restera tel quel'), 'statut alerte');
  }
  ouvrirDialogue($('dialogue-annulation'));
  $('confirmer-annulation').focus();
}
function bilanAnnulation(a, b) {
  const restantes = Number(b.restantes) || 0;
  if (b.annulees === a.operations.length && !b.conflits.length && !restantes) {
    const n = messagesDistincts(a.operations);
    return (n < 2 ? n + tx(' message remis en place.') : n + tx(' messages remis en place.')) + texteARapprocher(b);
  }
  const morceaux = [accord(b.annulees, tx('changement défait'), tx('changements défaits'))];
  if (b.conflits.length) morceaux.push(accord(b.conflits.length, tx('laissé en place car le message avait changé'), tx('laissés en place car les messages avaient changé')));
  if (restantes) morceaux.push(accord(restantes, tx('reste à défaire'), tx('restent à défaire')));
  return tx('Tri annulé en partie : ') + morceaux.join(', ') + '.' + texteARapprocher(b);
}
surClic($('confirmer-annulation'), async () => {
  const a = etat.annulation;
  etat.annulation = null;
  if (!a) return;
  try {
    informer(bilanAnnulation(a, await api('annuler', {id: a.passe, corps: {jeton: a.jeton}})));
  } catch (e) {
    const inconnu = Boolean(e && (e.code === 'reseau' || e.code === 'echeance'));
    $('erreur').textContent = inconnu ? tx('Pas de réponse : l’annulation a peut-être été faite. Le journal montre l’état réel.')
      : tx('L’annulation n’a pas pu se faire : ') + (etat.sessionFermee ? SESSION_FERMEE : (e && e.message ? e.message : String(e)));
  } finally {
    fermerDialogue($('dialogue-annulation'));
  }
  await rafraichirApresAnnulation();
});
async function rafraichirApresAnnulation() {
  const v = vueCourante();
  if (v === 'journal') await chargerJournal();
  else if (v === 'boite') await rafraichirBoite();
  else if (v === 'tris') await rendrePlan();
}
surClic($('garder-tri'), () => { etat.annulation = null; fermerDialogue($('dialogue-annulation')); informer(tx('Le tri est gardé : rien n’a été défait.')); });
// Échap (ou fermeture native) pendant la confirmation : rien n'est défait.
$('dialogue-annulation').addEventListener('cancel', () => { etat.annulation = null; });

// --- Règles ---------------------------------------------------------------------------------
function resumeRegle(definition) {
  const actions = (definition && definition.alors) || [];
  const texte = actions.map(a => libelleAction(a.action, a)).join(', ');
  return texte + (definition && definition.arreter ? tx(' ; les règles suivantes ne voient plus le message') : '');
}
function rendreRegles() {
  const corps = vider($('liste-regles'));
  const actives = [...etat.regles.values()].filter(r => r.statut === 'active').length;
  $('regles-compte').textContent = accord(etat.regles.size, tx('règle'), tx('règles')) + tx(', dont ') + actives + ' ' + (actives < 2 ? 'active' : 'actives');
  if (!etat.regles.size) { el(el(corps, 'tr'), 'td', tx('Aucune règle pour l’instant.'), 'vide-tableau').colSpan = 6; }
  for (const r of etat.regles.values()) {
    const tr = el(corps, 'tr');
    el(tr, 'td', r.ordre, 'nombre');
    el(tr, 'td', r.nom);
    el(tr, 'td', resumeRegle(r.definition) + (r.sans_effet === 'taille_non_relevee'
      ? tx(' : sans effet, la taille n’est pas relevée') : ''), 'petit');
    el(el(tr, 'td'), 'span', ETATS_REGLE[r.statut] || tx('Inconnu'), 'statut' + (r.statut === 'active' ? ' actif' : ''));
    el(tr, 'td', AUTEURS[r.auteur] || tx('Inconnu'));
    const td = el(el(tr, 'td'), 'div', null, 'actions-ligne');
    const active = r.statut === 'active';
    const b = bouton(td, active ? tx('Désactiver') : tx('Activer'), '');
    surClic(b, async () => {
      await api('regleActiver', {id: r.id, corps: {actif: !active}});
      informer(tx('Règle « ') + r.nom + tx(' » ') + (active ? tx('désactivée') : tx('activée : elle sera proposée dans chaque tri')) + '.');
      await chargerReferences(); rendreRegles();
    });
    const x = bouton(td, tx('Retirer'), 'lien');
    surClic(x, async () => {
      if (x.dataset.confirmer !== 'oui') {
        x.dataset.confirmer = 'oui'; x.textContent = tx('Confirmer le retrait');
        informer(tx('Cliquez « Confirmer le retrait » pour retirer la règle « ') + r.nom + tx(' ». Vos messages ne sont pas touchés.'));
        return;
      }
      await api('regleRetirer', {id: r.id, corps: {}});
      informer(tx('Règle « ') + r.nom + tx(' » retirée. Vos messages ne sont pas touchés.'));
      await chargerReferences(); rendreRegles();
    });
  }
}
const PARAMETRES_ACTION = {etiqueter: ['etiquette', tx('Étiquette')], deplacer: ['dossier', tx('Dossier')]};
function majParametreAction() {
  const p = PARAMETRES_ACTION[$('regle-action').value];
  $('regle-parametre-champ').hidden = !p;
  if (p) $('regle-parametre-libelle').textContent = p[1];
}
const DOSSIER_INTERDIT = tx('Corbeille et indésirables : clic seulement. Une règle ne peut pas y déplacer de message ; ')
  + tx('faites-le vous-même depuis la liste.');
function definitionSaisie() {
  const action = {action: $('regle-action').value};
  const p = PARAMETRES_ACTION[action.action];
  if (p) action[p[0]] = $('regle-parametre').value.trim();
  return {format: 1, nom: $('regle-nom').value.trim(),
    si: {champ: $('regle-champ').value, op: $('regle-op').value, valeur: $('regle-valeur').value.trim()},
    alors: [action], arreter: $('regle-arreter').checked};
}
function saisieIncomplete(d) {
  if (!d.nom) return tx('Donnez un nom à la règle.');
  if (!d.si.valeur) return tx('Indiquez la valeur à comparer.');
  const p = PARAMETRES_ACTION[d.alors[0].action];
  if (p && !d.alors[0][p[0]]) return tx('Indiquez ') + (p[0] === 'etiquette' ? tx('l’étiquette à poser.') : tx('le dossier de destination.'));
  return '';
}
$('regle-action').addEventListener('change', majParametreAction);
surClic($('essayer-regle'), async () => {
  const d = definitionSaisie();
  const manque = saisieIncomplete(d);
  if (manque) { $('essai-regle').textContent = manque; return; }
  let plan;
  try { plan = await api('simuler', {corps: {definitions: [d]}}); } catch (e) {
    // le détail de `simuler` est « Définition n : <code> » (pas une liste à virgules)
    if (e.code === 'regle_invalide' && /\bdossier_interdit\b/.test(e.detail || '')) {
      $('essai-regle').textContent = DOSSIER_INTERDIT;
      throw new Error(DOSSIER_INTERDIT);
    }
    throw e;
  }
  $('essai-regle').textContent = plan.messages_touches ? tx('Cette règle toucherait ') + accord(plan.messages_touches, 'message', 'messages') +
    tx(' aujourd’hui ; rien n’a été modifié.') : tx('Cette règle ne toucherait aucun message aujourd’hui ; rien n’a été modifié.');
});
surEnvoi($('form-regle'), async () => {
  const d = definitionSaisie();
  const manque = saisieIncomplete(d);
  if (manque) { $('essai-regle').textContent = manque; return; }
  let r;
  try { r = await api('regleCreer', {corps: {definition: d}}); } catch (e) {
    // le détail du serveur liste les codes d'erreur de la règle, séparés par des virgules.
    if (e.code === 'regle_invalide' && e.detail.split(',').map(x => x.trim()).includes('dossier_interdit')) {
      $('essai-regle').textContent = DOSSIER_INTERDIT;
      throw new Error(DOSSIER_INTERDIT);
    }
    throw e;
  }
  for (const id of ['regle-nom', 'regle-valeur', 'regle-parametre']) $(id).value = '';
  $('regle-arreter').checked = false;
  $('essai-regle').textContent = '';
  informer(tx('Règle « ') + r.regle.nom + tx(' » enregistrée, inactive. Essayez-la dans « Tris proposés », puis activez-la ici.'));
  await chargerReferences(); rendreRegles();
});
majParametreAction();

// --- Journal : tout ce qui a été fait (route du journal), puis les tris avec leur détail -------------
// Complément lisible d'une entrée : jamais un code ni un identifiant, seulement des noms et des comptes.
function complement(d) {
  if (!d || typeof d !== 'object') return '';
  const morceaux = [];
  const nb = v => (Array.isArray(v) ? v.length : (typeof v === 'number' ? v : null));
  if (typeof d.nom === 'string') morceaux.push(tx('« ') + d.nom + tx(' »'));
  if (typeof d.action === 'string') morceaux.push(libelleAction(d.action, d.parametres && typeof d.parametres === 'object' ? d.parametres : {etiquette: d.etiquette}));
  else if (typeof d.etiquette === 'string') morceaux.push(tx('« ') + d.etiquette + tx(' »'));
  if (nb(d.nouveaux) !== null) morceaux.push(accord(nb(d.nouveaux), tx('nouveau message'), tx('nouveaux messages')));
  if (nb(d.messages) !== null) morceaux.push(accord(nb(d.messages), 'message', 'messages'));
  if (nb(d.operations) !== null) morceaux.push(accord(nb(d.operations), tx('changement'), tx('changements')));
  if (nb(d.appliquees) !== null) morceaux.push(accord(nb(d.appliquees), tx('fait'), tx('faits')));
  if (nb(d.annulees) !== null) morceaux.push(accord(nb(d.annulees), tx('défait'), tx('défaits')));
  if (nb(d.conflits)) morceaux.push(accord(nb(d.conflits), tx('laissé en place'), tx('laissés en place')));
  return morceaux.join(' · ');
}
// Lignes par page de l’écran « Journal » (« Plus anciens » charge la suivante) ; le banc de la page peut la baisser.
const JOURNAL_PAGE = Math.min(500, Math.max(1, Number(typeof window !== 'undefined' && window.LUZ_JOURNAL_PAGE) || 50));
surClic($('journal-plus'), journalPlusAnciens);
function rendreJournal() {
  const pastilles = vider($('filtres-journal'));
  const presentes = new Set(etat.journal.map(e => e.categorie));
  for (const [cle, nom] of [['', tx('Tout')], ...Object.entries(CATEGORIES).filter(([c]) => presentes.has(c))]) {
    const b = bouton(pastilles, nom, 'pastille');
    b.setAttribute('aria-pressed', String(etat.categorie === cle));
    b.addEventListener('click', () => { etat.categorie = cle; rendreJournal(); });
  }
  const corps = vider($('liste-journal'));
  // la ligne « Mise à la corbeille » dit déjà le nombre de messages : une ligne par message répéterait la même chose
  const resumeCorbeille = etat.journal.some(e => e.evenement === 'corbeille_clic');
  const lignes = etat.journal.filter(e => (!etat.categorie || e.categorie === etat.categorie)
    && !(resumeCorbeille && e.evenement === 'corbeille_message'));
  if (!lignes.length) { el(el(corps, 'tr'), 'td', etat.categorie ? tx('Aucune activité dans cette catégorie.') : tx('Aucune activité pour le moment.'), 'vide-tableau').colSpan = 4; }
  for (const e of lignes) {
    ligneJournal(corps, e);
    for (const d of etat.deplies.get(e.id) || []) ligneJournal(corps, d).className = 'ligne-repliee';
  }
  $('journal-plus').hidden = !etat.journalSuite;
}
function ligneJournal(corps, e) {
  const tr = el(corps, 'tr');
  el(tr, 'td', date(e.horodatage), 'date');
  const quoi = el(tr, 'td', EVENEMENTS[e.evenement] || tx('Événement de l’application'));
  const plus = e.regroupe ? '' : e.evenement === 'corbeille_clic' ? complementCorbeille(e.details) : complement(e.details);
  if (plus) el(quoi, 'span', ' — ' + plus, 'doux');
  if (e.regroupe) ligneTri(quoi, e);
  el(tr, 'td', CATEGORIES[e.categorie] || tx('Autres'), 'petit doux');
  el(tr, 'td', AUTEURS[e.auteur] || tx('L’application'));
  return tr;
}
function complementCorbeille(d) {
  if (!d || typeof d !== 'object') return '';
  const nb = v => (typeof v === 'number' && v > 0 ? v : 0);
  const morceaux = [accord(nb(d.nombre), 'message', 'messages')];
  if (nb(d.conflits)) morceaux.push(accord(nb(d.conflits), tx('laissé en place'), tx('laissés en place')));
  if (nb(d.echecs)) morceaux.push(accord(nb(d.echecs), tx('non déplacé'), tx('non déplacés')));
  return morceaux.join(' · ');
}
// Un tri = une ligne : ses opérations sont repliées par le serveur, chargées au dépliage.
function ligneTri(quoi, e) {
  const n = e.regroupe.nombre, annulation = e.regroupe.phase === 'annulation';
  el(quoi, 'span', ' : ' + (annulation ? accord(n, tx('changement défait'), tx('changements défaits')) : accord(n, tx('changement'), tx('changements'))));
  const ouvert = etat.deplies.has(e.id);
  const b = bouton(quoi, ouvert ? tx('Masquer le détail') : tx('Voir le détail'), 'lien');
  b.setAttribute('aria-expanded', String(ouvert));
  surClic(b, () => deplierTri(e));
  const p = etat.passesParId.get(e.regroupe.passe);
  if (!annulation && p && p.etat === 'appliquee' && p.appliquee_le) {
    surClic(bouton(quoi, tx('Annuler ce tri'), 'lien'), () => demanderAnnulation(p.id, p.appliquee_le));
  }
}
async function deplierTri(e) {
  if (etat.deplies.has(e.id)) { etat.deplies.delete(e.id); rendreJournal(); return; }
  const detail = [];
  let avant = null;
  for (let i = 0; i < 1000; i++) {
    const q = 'passe=' + encodeURIComponent(e.regroupe.passe) + '&phase=' + e.regroupe.phase + '&limite=500' + (avant ? '&avant=' + avant : '');
    const r = await api('journal', {requete: q});
    detail.push(...r.entrees);
    if (!r.suite) break;
    avant = r.suite;
  }
  etat.deplies.set(e.id, detail);
  rendreJournal();
}
async function journalPlusAnciens() {
  if (!etat.journalSuite) return;
  const j = await api('journal', {requete: 'regrouper=1&limite=' + JOURNAL_PAGE + '&avant=' + etat.journalSuite});
  etat.journal = etat.journal.concat(j.entrees);
  etat.journalSuite = j.suite;
  rendreJournal();
}
function evenementsPasse(p) {
  const n = accord(p.operations, tx('changement'), tx('changements'));
  const sortie = [{quand: p.simulee_le, quoi: tx('Tri simulé (') + n + ')', qui: tx('Vous'), passe: p}];
  if (p.appliquee_le) sortie.push({quand: p.appliquee_le, quoi: tx('Tri appliqué (') + n + ')', qui: tx('Vous, par « Appliquer »'), passe: p});
  if (p.annulee_le) sortie.push({quand: p.annulee_le, quoi: tx('Tri annulé'), qui: tx('Vous, par « Annuler »'), passe: p});
  return sortie;
}
async function chargerJournal() {
  const [j, r] = await Promise.all([api('journal', {requete: 'regrouper=1&limite=' + JOURNAL_PAGE}), api('passes')]);
  etat.journal = j.entrees;
  etat.journalSuite = j.suite;
  etat.deplies = new Map();
  etat.passesParId = new Map(r.passes.map(p => [p.id, p]));
  rendreJournal();
  const lignes = r.passes.flatMap(evenementsPasse).sort((a, b) => String(b.quand).localeCompare(String(a.quand)));
  const corps = vider($('liste-tris'));
  if (!lignes.length) { el(el(corps, 'tr'), 'td', tx('Aucun tri pour le moment.'), 'vide-tableau').colSpan = 4; }
  for (const l of lignes) {
    const tr = el(corps, 'tr');
    el(tr, 'td', date(l.quand), 'date');
    el(tr, 'td', l.quoi);
    el(tr, 'td', l.qui);
    const td = el(tr, 'td');
    surClic(bouton(td, tx('Voir le détail'), 'lien'), () => detailPasse(l.passe));
    // Un bouton par tri encore annulable, sur la ligne de son application.
    if (l.passe.etat === 'appliquee' && l.quand === l.passe.appliquee_le && l.quoi.startsWith(tx('Tri appliqué'))) {
      surClic(bouton(td, tx('Annuler ce tri'), 'lien'), () => demanderAnnulation(l.passe.id, l.passe.appliquee_le));
    }
  }
  if (etat.triAOuvrir) { const id = etat.triAOuvrir; etat.triAOuvrir = null; await detailPasse({id}); }
}
// Depuis l'activité de l'assistant : ouvrir le journal sur le détail d'un tri.
function allerAuTri(passe) {
  // Fenêtre étroite : le panneau d'activité ouvert cache le contenu (`.principal` masqué) ; on le ferme d'abord.
  if (!$('activite').hidden && typeof matchMedia === 'function' && matchMedia('(max-width: 760px)').matches) basculerActivite(false);
  etat.triAOuvrir = passe;
  if (vueCourante() === 'journal') return chargerJournal();
  location.hash = '#journal';
  return null;
}
async function detailPasse(p) {
  const d = await api('passe', {id: p.id});
  $('detail-tri-titre').textContent = (ETATS_PASSE[d.passe.etat] || tx('Tri')) + tx(' — simulé le ') + date(d.passe.simulee_le);
  const ul = vider($('detail-tri-operations'));
  for (const o of d.operations) {
    const li = el(ul, 'li');
    const quoi = el(li, 'span', libelleAction(o.action, o.parametres), 'quoi');
    el(quoi, 'span', ' — ' + titreMessage(await messagePour(o.message_id)) + (o.regle === 'manuel' ? tx(' — par vous') : tx(' — règle ') + nomRegle(o.regle)), 'doux');
    el(li, 'span', changement(o.etat_avant, o.etat_apres), 'changement');
    el(li, 'span', STATUTS_OPERATION[o.statut] || tx('État inconnu'), 'statut' + (o.statut === 'conflit' || o.statut === 'echec' ? ' alerte' : ''));
  }
  $('panneau-detail-tri').hidden = false;
}

// --- Boîtes -----------------------------------------------------------------------------------
function rendreBoites() {
  const corps = vider($('liste-boites'));
  $('boites-compte').textContent = accord(etat.boites.size, tx('boîte branchée'), tx('boîtes branchées'));
  if (!etat.boites.size) { el(el(corps, 'tr'), 'td', tx('Aucune boîte branchée.'), 'vide-tableau').colSpan = 7; }
  for (const b of etat.boites.values()) {
    const tr = el(corps, 'tr');
    const nom = el(tr, 'td');
    el(nom, 'span', null, 'pastille-boite ' + teinte(b.id));
    el(nom, 'span', ' ' + b.nom_affiche);
    el(tr, 'td', b.adresse, 'chaine-longue');
    el(tr, 'td', typeBoite(b));
    el(tr, 'td', typeof b.messages === 'number' ? b.messages : '', 'nombre');
    el(tr, 'td', typeof b.non_lus === 'number' ? b.non_lus : '', 'nombre');
    const alerte = b.etat === 'erreur' || b.mot_de_passe === 'attendu' || b.mot_de_passe === 'compte_reconnexion' ||
    (b.etat === 'pret' && !!MOTIFS_BOITE[b.motif]);
    el(el(tr, 'td'), 'span', texteEtatBoite(b), 'statut' + (alerte ? ' alerte' : ''));
    el(tr, 'td', b.derniere_releve ? date(b.derniere_releve) : tx('Jamais'), 'date');
  }
  rendreGestionBoites();
  rendreLibelles();
}

// --- Libellés dans la messagerie : un interrupteur par boîte, « Reporter maintenant » ---------
const TEXTES_LIBELLES = {
  libelles_non_pris_en_charge: tx('Ce serveur ne gère pas les libellés : vos étiquettes restent dans Luz Mail.'),
  serveur_injoignable: tx('Serveur injoignable : réglage inchangé.'),
  libelles_eteints: tx('Allumez d’abord « Reporter mes étiquettes dans ma boîte ».')};
const libellesRefus = new Map();   // boîte -> texte du dernier refus, dit à côté de son interrupteur
let reportLibelles = null;         // aperçu en attente de « Confirmer » : {boite, apercu, minuteur}
const DUREE_CONFIRMATION_MS = 10 * 60 * 1000 - 15000;   // un peu avant l'expiration du jeton (10 min)
const libellesRestants = new Map(); // boîte -> étiquettes laissées pour un prochain report
function rendreLibelles() {
  const confirmation = $('confirmation-libelles');
  $('panneau-libelles').appendChild(confirmation);
  const liste = vider($('liste-libelles'));
  for (const b of etat.boites.values()) {
    if (b.active === false) continue;
    const li = el(liste, 'li', null, 'actions');
    el(li, 'strong', b.nom_affiche);
    const l = el(li, 'label', null, 'interrupteur');
    const c = el(l, 'input');
    c.type = 'checkbox'; c.checked = b.libelles === true;
    el(l, 'span', tx(' Reporter mes étiquettes dans ma boîte'));
    c.addEventListener('change', () => { effacerAnnonces(); Promise.resolve().then(() => basculerLibelles(b, c)).catch(signaler); });
    const refus = libellesRefus.get(b.id);
    if (refus) el(li, 'span', refus, 'statut alerte');
    if (b.libelles === true) {
      const r = bouton(li, libellesRestants.get(b.id) ? tx('Reporter les suivants') : tx('Reporter maintenant les étiquettes déjà posées'));
      surClic(r, () => preparerReportLibelles(b));
    }
    if (reportLibelles && reportLibelles.boite.id === b.id) li.appendChild(confirmation);
  }
}
async function basculerLibelles(b, c) {
  const voulu = c.checked;
  try {
    const r = await api('boiteLibelles', {id: b.id, corps: {actif: voulu}});
    libellesRefus.delete(b.id);
    b.libelles = r.actif === true;
    informer(b.nom_affiche + (b.libelles ? tx(' : vos étiquettes seront reportées en libellés dans votre messagerie.') : tx(' : vos étiquettes restent dans Luz Mail.')));
  } catch (e) {
    c.checked = !voulu;
    if (!(e instanceof ErreurApi) || !TEXTES_LIBELLES[e.code]) throw e;
    libellesRefus.set(b.id, TEXTES_LIBELLES[e.code]);
    b.libelles = false;
  }
  rendreLibelles();
}
function fermerReportLibelles() {
  if (reportLibelles) clearTimeout(reportLibelles.minuteur);
  reportLibelles = null; $('confirmation-libelles').hidden = true;
}
async function preparerReportLibelles(b) {
  fermerReportLibelles();
  libellesRefus.delete(b.id);
  const a = await api('boiteLibellesReporter', {id: b.id, corps: {}});
  if (!a.passe) { informer(a.phrase); return; }
  const minuteur = setTimeout(() => {
    if (!reportLibelles || reportLibelles.apercu !== a) return;
    fermerReportLibelles();
    libellesRefus.set(b.id, tx('Confirmation expirée : recommencez.'));
    rendreLibelles();
    informer(tx('Confirmation expirée : recommencez.'));
  }, Number(window.LUZ_CONFIRMATION_MS) || DUREE_CONFIRMATION_MS);
  reportLibelles = {boite: b, apercu: a, minuteur};
  $('confirmation-libelles-texte').textContent = b.nom_affiche + ' : ' + a.phrase;
  rendreLibelles();
  $('confirmation-libelles').hidden = false;
  $('confirmer-libelles').focus();
}
async function confirmerReportLibelles() {
  const g = reportLibelles;
  if (!g) return;
  fermerReportLibelles();
  const r = await api('appliquer', {id: g.apercu.passe, attente: 'libelles',
    corps: {jeton: g.apercu.jeton, empreinte: g.apercu.empreinte, decochees: []}});
  const restants = Number(g.apercu.restants) || 0;
  const morceaux = [accord(r.appliquees, tx('libellé reporté'), tx('libellés reportés'))];
  if (r.conflits.length) morceaux.push(accord(r.conflits.length, tx('laissé tel quel car le message avait changé'), tx('laissés tels quels car les messages avaient changé')));
  const autres = autresEchecs(r);
  if (autres.length) morceaux.push(accord(autres.length, tx('refusé'), tx('refusés')) + raisonsRefus(autres));
  if (refusLibelles(r)) morceaux.push(refusLibelles(r));
  if (restants) morceaux.push(restants + (restants < 2 ? tx(' reste') : tx(' restent')));
  informer(g.boite.nom_affiche + ' : ' + morceaux.join(', ') + '.' + (restants ? '' : tx(' Tout est reporté.')) + texteARapprocher(r));
  if (restants) libellesRestants.set(g.boite.id, restants); else libellesRestants.delete(g.boite.id);
  rendreLibelles();
  etat.annulable = g.apercu.passe;
  $('info-annuler').hidden = false;
}
surClic($('confirmer-libelles'), confirmerReportLibelles);
surClic($('renoncer-libelles'), () => { fermerReportLibelles(); informer(tx('Rien n’a été envoyé.')); });

// --- Boîtes IMAP : ajout, modification, mot de passe, retrait, test ----------------------
// Le mot de passe n'est lu dans son champ qu'au moment de l'envoi, part dans le CORPS d'un POST, puis le champ est
// vidé : il n'entre jamais dans `etat`, ni dans le stockage du navigateur, ni dans une adresse.
const MOTIFS_BOITE = {mot_de_passe_attendu: tx('Mot de passe attendu'), authentification_refusee: tx('Identifiant ou mot de passe refusé'),
  certificat_refuse: tx('Certificat refusé'), hote_interdit: tx('Serveur non permis'), serveur_indisponible: tx('Serveur injoignable'),
  erreur_connecteur: tx('Réponse illisible du serveur'), reglage_invalide: tx('Réglage illisible'),
  mot_de_passe_non_accepte: tx('Connexion par mot de passe refusée par ce serveur'),
  releve_partielle: tx('Relève partielle'), releve_incomplete: tx('Relève incomplète : relancez')};
const gestion = {prereglages: [], modifiee: null, minuteur: null, coffre: 'session'};
function typeBoite(b) {
  return CONNECTEURS[b.connecteur] || tx('Autre');
}
function texteEtatBoite(b) {
  if ((b.etat === 'erreur' || b.etat === 'pret') && MOTIFS_BOITE[b.motif]) return MOTIFS_BOITE[b.motif];
  if (b.mot_de_passe === 'attendu') return MOTIFS_BOITE.mot_de_passe_attendu;
  return ETATS_BOITE[b.etat] || tx('Inconnu');
}
async function rafraichirBoites() {
  await chargerReferences();
  if (!gestion.prereglages.length) {
    const p = await api('prereglages');
    gestion.prereglages = p.prereglages;
    gestion.coffre = p.coffre;
    gestion.domaines = p.domaines || {};
    gestion.domainesNon = p.domaines_non_pris_en_charge || [];
    const choix = vider($('boite-prereglage'));
    // ordre alphabétique, « Autre (IMAP) » en dernier ; choix par défaut posé explicitement
    for (const x of ordrePrereglages(p.prereglages)) {
      const o = el(choix, 'option', tx(x.nom_affiche)); o.value = x.id;
      if (x.id === 'imap_generique') o.defaultSelected = true;   // reset() du formulaire revient ici, pas à la 1re option
    }
    choix.value = 'imap_generique';
    const aides = vider($('boite-aides'));
    for (const a of p.aides) { const li = el(aides, 'li'); el(li, 'strong', a.fournisseur + ' : '); el(li, 'span', tx(a.texte)); }
    appliquerPrereglage();
  }
  rendreBoites();
}
function rendreGestionBoites() {
  const reglables = [...etat.boites.values()].filter(b => b.reglage);
  const attendues = reglables.filter(b => b.mot_de_passe === 'attendu');
  $('panneau-mots-de-passe').hidden = !attendues.length;
  const zone = vider($('liste-mots-de-passe'));
  for (const b of attendues) {
    const f = el(zone, 'form', null, 'actions');
    const l = el(f, 'label', null, 'champ');
    el(l, 'span', b.nom_affiche + ' (' + b.adresse + ')');
    const champ = el(l, 'input');
    champ.type = 'password'; champ.autocomplete = 'new-password';   // jamais pré-rempli par le navigateur
    el(f, 'button', tx('Garder pour ce lancement')).type = 'submit';
    surEnvoi(f, async () => {
      const mdp = champ.value;
      champ.value = '';
      if (!mdp) { informer(tx('Saisissez le mot de passe.')); return; }
      await api('boiteMotDePasse', {id: b.id, corps: {mot_de_passe: mdp}});
      informer(tx('Mot de passe gardé en mémoire pour ce lancement : ') + b.nom_affiche + '.');
      await rafraichirBoites();
    });
  }
  $('panneau-gerer').hidden = !reglables.length;
  const liste = vider($('gestion-boites'));
  for (const b of reglables) {
    const li = el(liste, 'li', null, 'actions');
    el(li, 'span', b.nom_affiche + ' — ' + b.reglage.hote + ':' + b.reglage.port);
    expliquerRefus(li, b);
    const rl = el(li, 'button', tx('Relever')); rl.type = 'button';
    surClic(rl, () => releverSurClic(rl, b.id, [b.id]));
    const t = el(li, 'button', tx('Tester')); t.type = 'button';
    surClic(t, async () => { afficherTest(await api('boiteTester', {corps: {id: b.id}}), b.reglage.hote); });
    const m = el(li, 'button', tx('Modifier')); m.type = 'button';
    surClic(m, () => remplirFormulaire(b));
    const r = el(li, 'button', tx('Retirer'), 'danger'); r.type = 'button';
    surClic(r, async () => {
      if (!window.confirm(tx('Retirer « ') + b.nom_affiche + tx(' » de Luz Mail ? Son mot de passe sera oublié. Rien ne change sur le serveur.'))) return;
      await api('boiteRetirer', {id: b.id, corps: {confirmation: 'RETIRER'}});
      informer(tx('Boîte retirée de Luz Mail : son mot de passe est oublié et l’assistant ne la lit plus.'));
      await rafraichirBoites();
    });
  }
}
function prereglageDe(id) { return gestion.prereglages.find(x => x.id === id); }
// Boîte refusée par un serveur qui n'accepte pas le mot de passe (motif `mot_de_passe_non_accepte`) : on dit pourquoi.
const TEXTE_REFUS_MOT_DE_PASSE = tx('Ce serveur refuse la connexion par mot de passe. Outlook.com, Hotmail et Live la refusent depuis le 16 septembre 2024 et exigent la connexion par le compte Microsoft, que cette version de Luz Mail ne propose pas.');
function expliquerRefus(li, b) {
  if (b.motif !== 'mot_de_passe_non_accepte') return;
  el(li, 'span', TEXTE_REFUS_MOT_DE_PASSE, 'statut alerte');
}
// Aide courte affichée sous le fournisseur (la note longue du préréglage reste dans « Réglages avancés »).
// Ce qui n'a pas été essayé avec un vrai compte le dit (Bridge) ; Outlook, Hotmail, Live : non pris en charge.
const AIDE_COURTE = {
  imap_generique: tx('Le serveur IMAP figure dans l’aide de votre fournisseur. Gmail, iCloud, Orange, Free, Yahoo… : choisissez-le plutôt dans la liste. ') +
    tx('Outlook, Hotmail, Live : non pris en charge par cette version.'),
  proton_bridge: tx('Proton Mail Bridge doit tourner sur cet ordinateur : le mot de passe IMAP et le certificat à exporter se trouvent ') +
    tx('dans le Bridge, pas dans votre compte. Non essayé avec un vrai Bridge.'),
};
// Serveur d'envoi proposé par préréglage (modifiable). Proton Mail Bridge : 127.0.0.1, port 1025, STARTTLS = réglage
// habituel du Bridge, SUPPOSÉ et non essayé ; le Bridge affiche le sien.
const SMTP_PREREGLE = {proton_bridge: {hote: '127.0.0.1', port: 1025}};
function appliquerPrereglage() {
  const p = gestion.prereglages.find(x => x.id === $('boite-prereglage').value);
  if (!p) return;
  $('boite-note').textContent = tx(p.note || '');
  $('boite-aide-courte').textContent = AIDE_COURTE[p.id] || (p.lu_le ? tx('Réglages lus sur la page d’aide de ') + p.nom_affiche +
    tx(' le ') + dateLue(p.lu_le) + tx(', modifiables dans « Réglages avancés ». ') + (p.id === 'gmail'
    ? tx('Essayé le 08/12/2026 avec un vrai compte : connexion réussie avec l’adresse complète et un mot de passe d’application.')
    : tx('Non essayé avec un vrai compte.')) : '');
  afficherConsigne(p);
  if (p.certificat_requis) $('boite-avances').open = true;          // champ obligatoire : jamais caché
  if (!gestion.modifiee) {
    $('boite-hote').value = p.hote || ''; $('boite-port').value = p.port; $('boite-tls').value = p.tls;
    // Suggestion en texte d'aide SEULEMENT (placeholder) : rien n'est envoyé tant que l'utilisateur ne l'a pas tapé
    // (un serveur plus ancien refuserait le champ).
    const e = SMTP_PREREGLE[p.id] || {hote: 'smtp.domaine.example', port: 465};
    $('boite-hote-smtp').value = ''; $('boite-port-smtp').value = '';
    $('boite-hote-smtp').placeholder = e.hote; $('boite-port-smtp').placeholder = String(e.port);
    // fournisseur connu : serveur d'envoi rempli (modifiable, effaçable)
    if (p.hote_smtp) { $('boite-hote-smtp').value = p.hote_smtp; $('boite-port-smtp').value = String(p.port_smtp); }
    recopierIdentifiant();
  }
}
// Préréglages des fournisseurs. Consigne sous le mot de passe ; lien vers SA page d'aide (forme d'URL web,
// nouvel onglet, sans référent, ouvert par clic) ; nom d'utilisateur selon la règle LUE du fournisseur.
function ordrePrereglages(liste) {
  const autres = liste.filter(x => x.id !== 'imap_generique').sort((a, b) => a.nom_affiche.localeCompare(b.nom_affiche, LANGUE));
  return autres.concat(liste.filter(x => x.id === 'imap_generique'));
}
function dateLue(t) { const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(t || ''); return m ? m[3] + '/' + m[2] + '/' + m[1] : ''; }
function afficherConsigne(p) {
  const c = p && p.consigne ? tx(p.consigne) : '';
  $('boite-consigne-bloc').hidden = !c;
  $('boite-consigne').textContent = c;
  $('boite-prerequis').textContent = c && p.prerequis ? tx('À faire d’abord : ') + tx(p.prerequis) : '';
  $('boite-prerequis').hidden = !(c && p.prerequis);
  const a = $('boite-aide-lien'), ok = Boolean(c && typeof p.aide === 'string'
    && /^[a-z]{5}:\/\/[a-z0-9.-]+\.[a-z]{2,}\/[^\s]*$/i.test(p.aide) && !/^javascript/i.test(p.aide));   // https strict côté serveur, schéma de 5 lettres ici
  a.hidden = !ok;
  if (ok) { a.href = p.aide; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.textContent = tx('Page d’aide de ') + p.nom_affiche + tx(' (nouvel onglet)'); }
  else a.removeAttribute('href');
}
function identifiantAttendu(a) {
  const p = prereglageDe($('boite-prereglage').value), r = p && p.identifiant;
  // `a_saisir` (forme non dite par l'aide) = l'adresse complète PROPOSÉE, modifiable dans les
  // réglages avancés.
  if (r === 'partie_locale') return a.includes('@') ? a.slice(0, a.lastIndexOf('@')) : a;
  return a;      // règle « adresse », ou aucune règle : comportement par défaut, l'adresse proposée
}
function recopierIdentifiant() {
  const a = $('boite-adresse').value.trim(), id = $('boite-identifiant').value.trim();
  if (!id || id === adresseRecopiee) { const v = identifiantAttendu(a); $('boite-identifiant').value = v; adresseRecopiee = v; }
  avertirIdentifiant();
}
// Fournisseur reconnu d'après le domaine de l'adresse (table du serveur), seulement si la liste est
// encore sur « Autre (IMAP) » (ou sur un choix fait ici même) et qu'aucun serveur n'a été saisi à la main.
function domaineDe(a) { const i = a.lastIndexOf('@'); return i < 0 ? '' : a.slice(i + 1).trim().toLowerCase(); }
function estNonPrisEnCharge(d) {
  return Boolean(d) && (gestion.domainesNon || []).some(m => m.endsWith('.*')
    ? d.startsWith(m.slice(0, -1)) && /^[a-z]{2,6}(\.[a-z]{2})?$/.test(d.slice(m.length - 1)) : d === m);
}
function adresseNonPriseEnCharge() { return estNonPrisEnCharge(domaineDe($('boite-adresse').value)); }
function reconnaitreFournisseur() {
  const d = domaineDe($('boite-adresse').value), sel = $('boite-prereglage');
  $('boite-microsoft').hidden = !estNonPrisEnCharge(d);
  if (gestion.modifiee || gestion.hoteSaisi || gestion.choixManuel) return;   // un choix de l'utilisateur prime
  const id = (gestion.domaines || {})[d], p = id && prereglageDe(id);
  const libre = sel.value === 'imap_generique' || (gestion.reconnu && sel.value === gestion.reconnu);
  if (!libre) return;
  const voulu = p ? id : (gestion.reconnu ? 'imap_generique' : sel.value);
  if (voulu === sel.value) return;
  sel.value = voulu;
  gestion.reconnu = p ? id : null;
  $('boite-reconnu').textContent = p ? tx('Fournisseur reconnu : ') + p.nom_affiche + tx('. Réglages remplis. ')
    + tx('Vous pouvez choisir « Autre (IMAP) » dans la liste.') : '';
  $('boite-reconnu').hidden = !p;
  appliquerPrereglage();
}
function lireFormulaireBoite() {
  const c = {prereglage: $('boite-prereglage').value, nom_affiche: $('boite-nom').value.trim(),
    adresse: $('boite-adresse').value.trim(), hote: $('boite-hote').value.trim(), port: Number($('boite-port').value) || '',
    tls: $('boite-tls').value, identifiant: $('boite-identifiant').value.trim(), fichier_ca: $('boite-certificat').value.trim(),
    dossier_corbeille: $('boite-corbeille').value.trim()};
  for (const k of Object.keys(c)) if (c[k] === '' && !(k === 'dossier_corbeille' && gestion.corbeilleAvant)) delete c[k];
  // Serveur d'envoi : envoyé s'il est rempli, ou vide pour l'EFFACER sur une boîte qui en avait un (un ancien serveur
  // sans ce champ ne le reçoit jamais vide : il le refuserait).
  const hs = $('boite-hote-smtp').value.trim(), ps = Number($('boite-port-smtp').value) || '';
  if (hs || gestion.smtpAvant) { c.hote_smtp = hs; c.port_smtp = hs ? ps : ''; }
  const mdp = $('boite-mdp').value;
  if (mdp) c.mot_de_passe = mdp;
  return c;
}
function viderFormulaireBoite() {
  $('form-boite').reset();
  gestion.modifiee = null;
  gestion.smtpAvant = false;
  gestion.corbeilleAvant = false;
  avertirIdentifiant();
  $('titre-form-boite').textContent = tx('Ajouter une boîte');
  $('boite-enregistrer').textContent = tx('Ajouter la boîte');
  $('boite-annuler').hidden = true;
  $('boite-avances').open = false;                                   // reset() ne referme pas un <details>
  gestion.hoteSaisi = false; gestion.reconnu = null; gestion.choixManuel = false;
  $('boite-reconnu').hidden = true; $('boite-microsoft').hidden = true;
  appliquerPrereglage();
}
function remplirFormulaire(b) {
  const r = b.reglage;
  gestion.modifiee = b.id;
  $('boite-prereglage').value = r.prereglage; $('boite-nom').value = b.nom_affiche; $('boite-adresse').value = b.adresse;
  $('boite-hote').value = r.hote; $('boite-port').value = r.port; $('boite-tls').value = r.tls;
  $('boite-identifiant').value = r.identifiant; $('boite-certificat').value = r.fichier_ca || ''; $('boite-mdp').value = '';
  $('boite-hote-smtp').value = r.hote_smtp || ''; $('boite-port-smtp').value = r.port_smtp || '';
  gestion.smtpAvant = Boolean(r.hote_smtp);
  $('boite-corbeille').value = r.dossier_corbeille || '';
  gestion.corbeilleAvant = Boolean(r.dossier_corbeille);
  gestion.compteAvant = [String(r.hote || '').trim(), String(r.identifiant || '').trim()];
  avertirIdentifiant();
  gestion.hotesAvant = [String(r.hote || '').trim(), String(r.hote_smtp || '').trim()];
  appliquerPrereglage();
  $('titre-form-boite').textContent = tx('Modifier « ') + b.nom_affiche + tx(' »');
  $('boite-enregistrer').textContent = tx('Enregistrer');
  $('boite-annuler').hidden = false;
  $('boite-avances').open = true;
  $('boite-resultat').textContent = '';
}
// Refus d'identification chez Gmail (préréglage ou serveur saisi à la main) = dire quoi faire.
function conseilRefus(r, hote) {
  if (r.motif !== 'authentification_refusee') return '';
  const g = prereglageDe('gmail');
  return String(hote || '').trim().toLowerCase() === 'imap.gmail.com' && g && g.consigne ? ' ' + tx(g.consigne) : '';
}
function afficherTest(r, hote) {
  if (r.serveur === 'envoi') {
    $('boite-resultat').textContent = r.connexion === 'reussie'
      ? tx('Serveur d’envoi : connexion et identification réussies. Aucun message n’a été envoyé.')
      : tx('Serveur d’envoi refusé : ') + tx(String(r.detail || '')) + tx(' Aucun message n’a été envoyé.');
    return;
  }
  $('boite-resultat').textContent = r.connexion === 'reussie'
    ? tx('Connexion réussie : ') + accord(r.dossiers, tx('dossier vu'), tx('dossiers vus')) + tx(' ; rien n’a été modifié.')
    : tx('Connexion refusée : ') + tx(String(r.detail || '')) + conseilRefus(r, hote);
}
$('boite-prereglage').addEventListener('change', () => {
  gestion.reconnu = null; gestion.choixManuel = true; $('boite-reconnu').hidden = true;   // choix de l'utilisateur : plus rien d'automatique
  appliquerPrereglage();
});
$('boite-hote').addEventListener('input', () => { gestion.hoteSaisi = Boolean($('boite-hote').value.trim()); avertirCompte(); });
// Nom d'utilisateur pré-rempli avec l'adresse (modifiable) ; avertissement NON bloquant
function avertirIdentifiant() {
  const id = $('boite-identifiant').value.trim(), a = $('boite-adresse').value.trim(), attendu = identifiantAttendu(a);
  const texte = /\s/.test(id) ? tx('Le nom d’utilisateur contient une espace : la plupart des serveurs attendent l’adresse complète.')
    : (id && a && attendu && id !== attendu) ? (attendu === a
      ? tx('Le nom d’utilisateur diffère de l’adresse : vérifiez-le, la plupart des serveurs attendent l’adresse complète.')
      : tx('Le nom d’utilisateur diffère de la partie avant le @ de l’adresse : vérifiez-le, ce fournisseur l’attend en général ainsi.')) : '';
  $('boite-identifiant-avert').textContent = texte;
  $('boite-identifiant-avert').hidden = !texte;
  $('boite-connexion-avec').textContent = id ? tx('Connexion avec : ') + id + (texte ? tx(', à vérifier dans « Réglages avancés »') : '') : '';
  if (texte && !$('boite-avances').open && /\s/.test(id)) $('boite-avances').open = true;
  avertirCompte();
}
function avertirCompte() {
  const avant = gestion.modifiee ? gestion.compteAvant : null;
  const change = Boolean(avant) && ($('boite-hote').value.trim() !== avant[0] || $('boite-identifiant').value.trim() !== avant[1]);
  $('boite-compte-avert').textContent = change ? tx('Autre serveur ou autre nom d’utilisateur : les messages déjà relevés restent, ')
    + tx('mais aucune action n’est possible avant la prochaine relève de cette boîte.') : '';
  $('boite-compte-avert').hidden = !change;
}
let adresseRecopiee = '';
$('boite-adresse').addEventListener('input', () => { reconnaitreFournisseur(); recopierIdentifiant(); });   // selon la règle du fournisseur
$('boite-identifiant').addEventListener('input', avertirIdentifiant);
surClic($('boite-annuler'), viderFormulaireBoite);
// Adresse Outlook.com, Hotmail, Live : l'explication, et rien ne part.
function refuserNonPrisEnCharge() {
  if (gestion.modifiee || !adresseNonPriseEnCharge()) return false;
  $('boite-microsoft').hidden = false;
  $('boite-resultat').textContent = tx('Rien n’a été essayé : cette adresse n’est pas prise en charge, voyez l’explication sous l’adresse.');
  return true;
}
surClic($('boite-tester'), async () => {
  if (refuserNonPrisEnCharge()) return;
  const c = lireFormulaireBoite();
  $('boite-resultat').textContent = tx('Essai en cours…');
  const enregistres = Boolean(gestion.modifiee && !c.mot_de_passe);
  afficherTest(await api('boiteTester', {corps: enregistres ? {id: gestion.modifiee} : c}), $('boite-hote').value);
  if (enregistres) $('boite-resultat').textContent += tx(' Essai fait avec les réglages enregistrés, pas ceux en cours de saisie.');
});
surClic($('boite-tester-envoi'), async () => {
  if (refuserNonPrisEnCharge()) return;
  const c = lireFormulaireBoite();
  $('boite-resultat').textContent = tx('Essai du serveur d’envoi en cours, aucun message ne part…');
  const corps = gestion.modifiee && !c.mot_de_passe ? {id: gestion.modifiee} : c;
  afficherTest(await api('boiteTester', {corps: Object.assign(corps, {envoi: true})}));
});
surEnvoi($('form-boite'), async () => {
  const c = lireFormulaireBoite();
  $('boite-mdp').value = '';
  if (refuserNonPrisEnCharge()) return;                               // rien ne part
  if (gestion.modifiee) {
    // le serveur oublie le mot de passe si l'hôte change ; on le demande ici, avant tout envoi.
    const avant = gestion.hotesAvant || ['', ''];
    const hoteChange = String(c.hote || '') !== avant[0]
      || $('boite-hote-smtp').value.trim() !== avant[1];
    if (hoteChange && !c.mot_de_passe) {
      $('boite-resultat').textContent = tx('Le serveur a changé : saisissez le mot de passe dans ce formulaire, puis « Enregistrer ». ')
        + tx('Rien n’a été enregistré.');
      $('boite-mdp').focus();
      return;
    }
    await api('boiteModifier', {id: gestion.modifiee, corps: c});
    informer(tx('Boîte modifiée.'));
  } else {
    if (!c.mot_de_passe) { informer(tx('Le mot de passe est requis pour ajouter une boîte.')); return; }
    const r = await api('boiteCreer', {corps: c});
    viderFormulaireBoite();
    await rafraichirBoites();
    gestion.ajoutee = r.boite.id;                                       // un bouton, pas de relève auto
    $('boite-apres-ajout').hidden = false;
    informer(tx('Boîte ajoutée : ') + r.boite.nom_affiche + tx('. « Relever maintenant » lit ses derniers messages.'));
    return;
  }
  viderFormulaireBoite();
  await rafraichirBoites();
});
surClic($('boite-relever-maintenant'), async () => {
  const id = gestion.ajoutee;
  $('boite-apres-ajout').hidden = true;
  if (id) await releverSurClic($('boite-relever-maintenant'), id, [id]);
});
surClic($('gerer-relever-tout'), () => releverSurClic($('gerer-relever-tout'), null,
  [...etat.boites.values()].filter(b => b.reglage && b.active !== false).map(b => b.id)));
// Relève automatique : sans clic, toutes les N minutes, tant que la page est ouverte.
function armerReleveAuto(minutes) {
  clearInterval(gestion.minuteur);
  gestion.minuteur = null;
  const n = Number(minutes);
  if (n > 0) gestion.minuteur = setInterval(() => {
    if (!etat.sessionFermee) releverSurClic(null).catch(signaler);
  }, n * 60000);
}
async function chargerReglagesBoites() {
  try { await chargerReglagesBoitesSansGarde(); } catch (e) { signaler(e); }
  // Lancement en mode session : chaque boîte réglée attend son mot de passe ; on le dit tout de suite, sur toute vue.
  const attendues = [...etat.boites.values()].filter(b => b.mot_de_passe === 'attendu').length;
  if (attendues) informer(accord(attendues, tx('boîte attend'), tx('boîtes attendent')) + tx(' son mot de passe pour ce lancement : écran Boîtes, « Mots de passe à saisir ».'));
}
async function chargerReglagesBoitesSansGarde() {
  const r = await api('reglages');
  $('reglage-releve').value = r.reglages.releve_auto;
  gestion.releve = r.reglages.releve_auto;
  for (const x of document.querySelectorAll('input[name="coffre"]')) x.checked = x.value === r.reglages.coffre;
  $('coffre-en-service').textContent = tx('En service pour ce lancement : ') +
    (r.coffre_en_service === 'session' ? tx('mode session.') : tx('trousseau de cet ordinateur, à l’essai.'));
  armerReleveAuto(r.reglages.releve_auto);
}
$('reglage-releve').addEventListener('change', () => {
  api('reglages', {corps: {releve_auto: $('reglage-releve').value}}).then(r => {
    gestion.releve = r.reglages.releve_auto;
    armerReleveAuto(r.reglages.releve_auto);
    informer(r.reglages.releve_auto === '0' ? tx('Relève automatique arrêtée.') : tx('Relève automatique réglée.'));
  }).catch(e => { if (gestion.releve !== undefined) $('reglage-releve').value = gestion.releve; signaler(e); });
});
for (const x of document.querySelectorAll('input[name="coffre"]')) {
  surClic(x, async () => {
    try { await api('reglages', {corps: {coffre: x.value}}); } catch (e) { chargerReglagesBoitesSansGarde().catch(() => {}); throw e; }
    informer(tx('Choix du coffre enregistré : il vaudra au prochain lancement.'));
  });
}

// --- Réglages -------------------------------------------------------------------------------
const THEMES = ['systeme', 'clair', 'sombre'];
function poserTheme(t) {
  const v = THEMES.includes(t) ? t : 'systeme';
  document.documentElement.dataset.theme = v;
  memoire('luz-mail-theme', v);
  for (const r of document.querySelectorAll('input[name="theme"]')) r.checked = r.value === v;
}
async function chargerTheme() {
  try {
    const r = (await api('reglages')).reglages;
    poserTheme(r.theme);
    // le serveur nomme le dossier des suggestions dans la langue affichée
    if (r.langue && r.langue !== LANGUE) await api('reglages', {corps: {langue: LANGUE}});
  } catch (e) { signaler(e); }
}
for (const r of document.querySelectorAll('input[name="langue"]')) {
  r.checked = r.value === LANGUE;
  r.addEventListener('change', () => {
    memoire('luz-mail-langue', r.value);
    const q = new URLSearchParams(location.search);
    q.set('lang', r.value);
    location.replace(location.pathname + '?' + q + location.hash);
  });
}
for (const r of document.querySelectorAll('input[name="theme"]')) {
  surClic(r, async () => {
    const t = r.value;
    const rep = await api('reglages', {corps: {theme: t}});
    poserTheme(rep.reglages.theme);
    informer(tx('Thème enregistré.'));
  });
}
// Mot à taper dans la langue affichée ; l'API attend toujours EFFACER, envoyé seulement après la saisie exacte.
const MOT_EFFACER = LANGUE === 'en' ? 'DELETE' : 'EFFACER';
$('confirmation-effacer').addEventListener('input', () => { $('bouton-effacer').disabled = $('confirmation-effacer').value !== MOT_EFFACER; });
surEnvoi($('form-effacer'), async () => {
  if ($('confirmation-effacer').value !== MOT_EFFACER) return;
  await api('effacer', {corps: {confirmation: 'EFFACER'}});
  $('confirmation-effacer').value = '';
  $('bouton-effacer').disabled = true;
  etat.messages.clear(); etat.messageOuvert = null; etat.plan = null; etat.selection.clear();
  fermerLecture();
  informer(tx('Toutes les données de Luz Mail ont été effacées de cet ordinateur.'));
  await chargerReferences();
  await chargerEtat();
});

// --- Assistant IA : activation de la prise, commande à copier, activité en direct ----------
// Tout texte venu d'un mail (expéditeur, objet) ou de l'assistant (motif, brouillon) s'affiche par textContent.
const OUTILS_IA = {lister_boites: tx('a listé les boîtes confiées'), lister_messages: tx('a listé des messages'),
  lire_message: tx('a lu un message'), lire_regles: tx('a lu vos règles'), lister_etiquettes: tx('a lu les étiquettes'),
  lister_propositions: tx('a relu ses propositions'), proposer_tri: tx('a proposé un classement'),
  proposer_regle: tx('a proposé une règle'), proposer_brouillon: tx('a proposé un brouillon')};
const NATURES_IA = {classement: tx('Classement proposé'), regle: tx('Règle proposée'), brouillon: tx('Brouillon de réponse proposé'), resume: tx('Résumé')};
let minuterieActivite = null;
function commandesClients(a) {
  const args = ['-B', '-I', a.lanceur, '--donnees', a.donnees];
  const bloc = JSON.stringify({mcpServers: {'luz-mail': {command: a.python, args}}}, null, 2);
  const shell = x => "'" + String(x).replace(/'/g, "'\\''") + "'";
  return {
    'claude-desktop': bloc,
    'claude-code': 'claude mcp add luz-mail -- ' + [a.python, ...args].map(shell).join(' '),
    codex: '[mcp_servers.luz-mail]\ncommand = ' + JSON.stringify(a.python) + '\nargs = ' + JSON.stringify(args),
    local: bloc,
  };
}
async function chargerAssistant() {
  const [a, b] = await Promise.all([api('assistant'), api('boites')]);
  etat.versionIA = a.version_acceptation;
  $('assistant-etat').textContent = a.active ? tx('Branché') : tx('Non branché');
  const zone = vider($('assistant-boites'));
  for (const x of b.boites) {
    const l = el(zone, 'label', '', 'case-ligne');
    const c = el(l, 'input'); c.type = 'checkbox'; c.value = x.id; c.checked = a.boites.includes(x.id);
    l.append(' ' + x.nom_affiche);
  }
  for (const [id, texte] of Object.entries(commandesClients(a))) $('commande-' + id).textContent = texte;
  // Un serveur plus ancien n'a pas les routes de l'assistant par clé d'API : l'écran et l'activité restent utilisables.
  await chargerCleApi().catch(() => { $('api-etat').textContent = tx('Voie par clé d’API indisponible : relancez Luz Mail.'); });
  $('assistant-eteindre').disabled = !a.active;
  await chargerActivite();
}
surEnvoi($('form-assistant'), async () => {
  const boites = [...document.querySelectorAll('#assistant-boites input:checked')].map(c => c.value);
  if (!$('assistant-accepte').checked) { informer(tx('Cochez « J’ai lu » pour brancher l’assistant.')); return; }
  if (!boites.length) { informer(tx('Choisissez au moins une boîte à confier.')); return; }
  await api('assistantActiver', {corps: {actif: true, boites, acceptation: etat.versionIA}});
  await chargerAssistant(); await chargerEtat();
  informer(tx('Assistant branché : ') + accord(boites.length, tx('boîte confiée'), tx('boîtes confiées')) + tx('. Copiez la commande dans votre client d’IA.'));
});
surClic($('assistant-eteindre'), async () => {
  await api('assistantActiver', {corps: {actif: false}});
  await chargerAssistant(); await chargerEtat();
  informer(tx('Assistant débranché : il ne peut plus rien lire.'));
});
function titreIA(t) { return t ? t.expediteur + ' — ' + (t.objet || tx('(sans objet)')) : tx('message introuvable'); }
async function chargerActivite() {
  if (etat.confirmationIA) return;          // une confirmation est ouverte : on ne la redessine pas sous le clic
  // Toutes les propositions : en attente d'un côté, décidées de l'autre ; rien ne disparaît sans trace.
  const [a, p] = await Promise.all([api('activite', {requete: 'limite=30'}), api('propositions')]);
  const attente = p.propositions.filter(x => x.statut === 'proposee');
  const decidees = p.propositions.filter(x => x.statut !== 'proposee')
    .sort((x, y) => String(y.decidee_le || y.cree_le || '').localeCompare(String(x.decidee_le || x.cree_le || ''))).slice(0, 10);
  $('activite-etat').textContent = a.active ? tx('Assistant branché : ce qu’il lit et propose s’affiche ici, en direct.')
    : tx('Assistant débranché : il ne peut rien lire.');
  const ul = vider($('activite-lectures'));
  for (const e of a.entrees) {
    const li = el(ul, 'li');
    el(li, 'div', date(e.horodatage, true) + tx(' · L’assistant ') + (OUTILS_IA[e.outil] || e.outil) + (e.refus ? tx(' — refusé : ') + e.refus : ''));
    for (const id of e.messages.slice(0, 5)) el(li, 'div', titreIA(e.titres[id]), 'doux');
  }
  $('activite-lectures-vide').hidden = a.entrees.length > 0;
  const up = vider($('activite-propositions'));
  for (const x of attente) rendreProposition(up, x);
  $('activite-propositions-vide').hidden = attente.length > 0;
  const ud = vider($('activite-decidees'));
  for (const x of decidees) rendreDecidee(ud, x);
  $('activite-decidees-vide').hidden = decidees.length > 0;
}
// Champs `decidee_le`, `passe` : facultatifs (un serveur plus ancien ne les donne pas ; rien ne doit casser).
function rendreDecidee(ul, x) {
  const li = el(ul, 'li');
  const acceptee = x.statut === 'acceptee';
  el(li, 'div', (NATURES_IA[x.nature] || x.nature) + ' — ' + (acceptee ? tx('acceptée') : tx('refusée')), 'decision');
  el(li, 'div', (x.decidee_le ? date(x.decidee_le, true) + ' · ' : '') + tx('par vous'), 'doux');
  const c = x.contenu || {};
  let resultat = tx('Refusée : rien n’a été modifié.');
  if (acceptee && x.nature === 'classement') resultat = tx('Appliquée : ') + accord((c.operations || []).length, tx('changement proposé'), tx('changements proposés')) + tx(' ; le journal dit s’il a été annulé depuis.');
  if (acceptee && x.nature === 'regle') resultat = tx('Règle ajoutée en « Proposée, à valider » dans Règles.');
  if (acceptee && x.nature === 'brouillon') resultat = tx('Brouillon enregistré, jamais envoyé.');
  el(li, 'div', resultat);
  if (acceptee && x.passe) {
    const zone = el(li, 'div', '', 'actions');
    surClic(bouton(zone, tx('Voir le tri dans le journal'), 'lien'), () => allerAuTri(x.passe));
  }
}
function rendreProposition(ul, x) {
  const li = el(ul, 'li');
  const c = x.contenu;
  el(li, 'strong', NATURES_IA[x.nature] || x.nature);
  if (x.nature === 'classement') for (const o of c.operations) el(li, 'div', libelleAction(o.action, o.parametres) + ' : ' + titreIA(x.titres[o.message_id]));
  if (x.nature === 'regle') {
    el(li, 'div', tx('« ') + c.definition.nom + tx(' »') + ' — ' + resumeRegle(c.definition));
    el(li, 'div', tx('Simulation : ') + accord(c.simulation.messages_touches, tx('message concerné'), tx('messages concernés')), 'doux');
  }
  if (x.nature === 'brouillon') { el(li, 'div', tx('Réponse à ') + titreIA(x.titres[x.message_id])); el(li, 'div', c.texte, 'doux'); }
  if (c.motif) el(li, 'div', tx('Motif donné par l’assistant : ') + c.motif, 'doux');
  const zone = el(li, 'div', '', 'actions');
  surClicUnique(bouton(zone, x.nature === 'classement' ? tx('Voir l’aperçu') : tx('Accepter'), 'primaire'), () => accepterProposition(x, zone));
  surClicUnique(bouton(zone, tx('Refuser')), async () => {
    await api('refuser', {id: x.id, corps: {}});
    informer(tx('Proposition refusée : rien n’a été modifié.'));
    await chargerActivite();
  });
}
async function accepterProposition(x, zone) {
  const r = await api('accepter', {id: x.id, corps: {}});
  if (x.nature !== 'classement') {
    informer(x.nature === 'regle' ? tx('Règle ajoutée en « Proposée, à valider » : activez-la dans Règles si sa simulation vous convient.')
      : tx('Brouillon enregistré dans Luz Mail, adressé à l’expéditeur. Rien n’a été envoyé.'));
    await chargerActivite();
    return;
  }
  if (!r.jeton) { informer(tx('Rien à changer : les messages sont déjà dans cet état.')); return; }
  etat.confirmationIA = true;
  vider(zone);
  el(zone, 'span', accord(r.operations.length, tx('changement'), tx('changements')) + tx('. Rien n’est fait avant « Appliquer ».'));
  const fin = async texte => { etat.confirmationIA = false; informer(texte); await chargerActivite(); };
  surClic(bouton(zone, tx('Appliquer'), 'primaire'), async () => {
    // try/finally : un refus (jeton expiré, plan périmé, session fermée) ne fige jamais le suivi en direct.
    try {
      const b = await api('appliquer', {id: r.passe, corps: {jeton: r.jeton, empreinte: r.empreinte, decochees: []}});
      informer(tx('Proposition appliquée : ') + bilanApplication(b) + '.' + texteARapprocher(b));
      etat.annulable = r.passe; $('info-annuler').hidden = false;
    } finally {
      etat.confirmationIA = false;
      chargerActivite().catch(() => {});
    }
  });
  surClic(bouton(zone, tx('Renoncer')), () => fin(tx('Rien n’a été modifié.')));
}
function suivreActivite() {
  const voir = !$('activite').hidden || vueCourante() === 'assistant';
  if (!voir) etat.confirmationIA = false;      // aperçu laissé en plan : on le ferme en quittant
  if (voir && !minuterieActivite) {
    minuterieActivite = setInterval(() => { if (!document.hidden && !etat.sessionFermee) chargerActivite().catch(() => {}); }, 3000);
  }
  if (!voir && minuterieActivite) { clearInterval(minuterieActivite); minuterieActivite = null; }
}

// --- Brouillons et envoi -------------------------------------------------------------
// Texte brut seulement (textContent / value) ; l'envoi : réglage, aperçu complet, adresse retapée, puis envoi.
function adressesSaisies() { return $('brouillon-a').value.split(',').map(x => x.trim()).filter(Boolean); }
function remplirBoitesBrouillon(choisie) {
  const s = vider($('brouillon-boite'));
  for (const b of etat.boites.values()) {
    if (b.etat === 'desactivee') continue;
    const o = el(s, 'option', b.nom_affiche + ' — ' + b.adresse); o.value = b.id;
  }
  s.value = choisie || (s.firstChild ? s.firstChild.value : '');
}
async function chargerBrouillons() {
  $('brouillons-indispo').hidden = true;
  let r;
  try { r = await api('brouillons'); } catch (e) {
    if (e.statut === 404) { $('brouillons-indispo').hidden = false; $('nouveau-brouillon').disabled = true; return; }
    throw e;
  }
  $('nouveau-brouillon').disabled = false;
  etat.envoiActif = r.envoi === 'active';
  $('brouillons-envoi-etat').textContent = etat.envoiActif ? tx('Envoi autorisé : chaque envoi demande l’aperçu et l’adresse retapée.')
    : tx('Envoi éteint : les brouillons restent ici. Pour envoyer, Réglages, « Envoi de messages ».');
  $('brouillon-envoyer').disabled = !etat.envoiActif;
  $('compte-brouillons').textContent = r.brouillons.length ? String(r.brouillons.length) : '';
  const ul = vider($('liste-brouillons'));
  $('brouillons-vide').hidden = r.brouillons.length > 0;
  for (const b of r.brouillons) {
    const li = el(ul, 'li');
    el(li, 'strong', b.objet || tx('(sans objet)'));
    el(li, 'span', tx(' — à ') + (b.destinataires.join(', ') || tx('personne pour l’instant')) + ' · ' + AUTEURS_BROUILLON[b.auteur] + ' · ' + date(b.cree_le, true));
    if (b.destinataire_change) el(li, 'span', tx(' · Destinataire changé'), 'alerte-texte');
    if (b.a_verifier) el(li, 'span', tx(' · Envoi à vérifier'), 'alerte-texte');
    surClic(bouton(li, tx('Ouvrir')), () => ouvrirBrouillon(b));
  }
  const ouvert = etat.brouillonOuvert && r.brouillons.find(b => b.id === etat.brouillonOuvert);
  if (ouvert) ouvrirBrouillon(ouvert); else if (etat.brouillonOuvert !== '') fermerBrouillon();
}
function ouvrirBrouillon(b) {
  etat.brouillonOuvert = b ? b.id : '';
  etat.brouillonVu = b || null;
  $('form-brouillon').hidden = false;
  $('brouillon-titre').textContent = b ? (b.en_reponse_a ? tx('Réponse') : tx('Brouillon')) : tx('Nouveau message');
  $('brouillon-auteur').textContent = b ? AUTEURS_BROUILLON[b.auteur] + tx(', le ') + date(b.cree_le) : tx('Écrit par vous');
  remplirBoitesBrouillon(b ? b.boite : '');
  $('brouillon-a').value = b ? b.destinataires.join(', ') : '';
  $('brouillon-objet').value = b ? b.objet : '';
  $('brouillon-texte').value = b ? b.texte : '';
  const alerte = $('brouillon-alerte');
  // Préparé par l'assistant ou une règle avec une adresse refusée : « À » reste vide, à remplir.
  const sansDestinataire = Boolean(b && b.auteur !== 'utilisateur' && !b.destinataires.length);
  $('brouillon-a').placeholder = sansDestinataire ? tx('À remplir : adresse du destinataire') : '';
  alerte.hidden = !(b && (b.destinataire_change || sansDestinataire));
  // Case « J'ai vu… » : jamais cochée d'office ; elle reste cochée seulement pour ce brouillon et ces destinataires.
  $('brouillon-vu-ligne').hidden = !(b && b.destinataire_change);
  if (!b || etat.caseVuPour !== b.id + '|' + b.destinataires.join(',')) $('brouillon-vu').checked = false;
  alerte.textContent = b && b.destinataire_change ? tx('Destinataire changé : ') + AUTEURS_BROUILLON[b.auteur].toLowerCase()
    + tx(' visait ') + (b.destinataires_attendus || []).join(', ') + tx(', le brouillon vise maintenant ') + b.destinataires.join(', ') + '.'
    : sansDestinataire ? tx('Aucun destinataire : l’adresse de l’expéditeur a une forme non sûre, ')
      + tx('remplissez vous-même le champ « À ».') : '';
  $('brouillon-abandonner').disabled = !b;
  $('brouillon-envoyer').disabled = !etat.envoiActif;
  const aVerifier = Boolean(b && b.a_verifier);
  $('brouillon-verifier').hidden = !aVerifier;
  if (aVerifier) { $('brouillon-envoyer').disabled = true; $('brouillon-abandonner').disabled = true; }
  $('brouillon-enregistrer').disabled = aVerifier;
}
function fermerBrouillon() { etat.brouillonOuvert = ''; etat.brouillonVu = null; etat.caseVuPour = ''; $('form-brouillon').hidden = true; }
$('brouillon-vu').addEventListener('change', () => {
  etat.caseVuPour = $('brouillon-vu').checked ? (etat.brouillonOuvert || '') + '|' + adressesSaisies().join(',') : '';
});
$('brouillon-a').addEventListener('input', () => { $('brouillon-vu').checked = false; etat.caseVuPour = ''; });
async function enregistrerBrouillon() {
  const enregistrer = $('brouillon-enregistrer');
  if (enregistrer.disabled) return null;          // requête en cours, ou envoi à vérifier
  const corps = {boite: $('brouillon-boite').value, destinataires: adressesSaisies(), objet: $('brouillon-objet').value,
    texte: $('brouillon-texte').value};
  enregistrer.disabled = true;
  let r;
  try {
    r = etat.brouillonOuvert ? await api('brouillonModifier', {id: etat.brouillonOuvert, corps}) : await api('brouillonCreer', {corps});
  } finally { enregistrer.disabled = false; }
  etat.brouillonOuvert = r.brouillon.id;
  await chargerBrouillons();
  informer(tx('Brouillon enregistré. Rien n’est envoyé.'));
  return r.brouillon;
}
surEnvoi($('form-brouillon'), enregistrerBrouillon);
surClic($('nouveau-brouillon'), () => ouvrirBrouillon(null));
surClic($('brouillon-fermer'), fermerBrouillon);
surClic($('brouillon-abandonner'), async () => {
  if (!etat.brouillonOuvert) return;
  await api('brouillonAbandonner', {id: etat.brouillonOuvert, corps: {}});
  fermerBrouillon();
  await chargerBrouillons();
  informer(tx('Brouillon abandonné : il reste dans Luz Mail, hors de la liste.'));
});
surClic($('brouillon-parti'), async () => {
  if (!etat.brouillonOuvert || !window.confirm(tx('Il sera rangé comme envoyé.'))) return;
  await api('brouillonParti', {id: etat.brouillonOuvert, corps: {}});
  fermerBrouillon();
  await chargerBrouillons();
  informer(tx('Marqué envoyé : rien n’est reparti.'));
});
surClic($('brouillon-pas-parti'), async () => {
  if (!etat.brouillonOuvert || !window.confirm(tx('Le message pourra être renvoyé.'))) return;
  const r = await api('brouillonPasParti', {id: etat.brouillonOuvert, corps: {}});
  ouvrirBrouillon(r.brouillon);
  await chargerBrouillons();
  informer(tx('Brouillon rouvert : vous pouvez le modifier ou l’envoyer.'));
});
surClic($('brouillon-envoyer'), async () => {
  const b = await enregistrerBrouillon();   // l'aperçu porte sur ce qui est À L'écran, enregistré d'abord
  if (!b) return;
  const corps = {brouillon: b.id};
  if (b.destinataire_change) {                 // geste de l'utilisateur exigé : la case, jamais d'office
    if (!$('brouillon-vu').checked) {
      $('brouillon-vu-ligne').hidden = false;
      informer(tx('Destinataire changé : vérifiez-le, cochez « J’ai vu que le destinataire a changé », puis « Envoyer ». Rien n’est parti.'));
      return;
    }
    corps.destinataires_vus = true;
  }
  const a = await api('envoiApercu', {corps});
  etat.envoi = a;
  $('envoi-alerte').hidden = !a.destinataire_change;
  $('envoi-alerte').textContent = a.destinataire_change ? tx('Attention : destinataire changé depuis la proposition (prévu : ')
    + (a.destinataires_attendus || []).join(', ') + ').' : '';
  $('envoi-de').textContent = a.de;
  $('envoi-a').textContent = a.destinataires.join(', ');
  $('envoi-objet').textContent = a.objet || tx('(sans objet)');
  $('envoi-taille').textContent = taille(a.taille);
  $('envoi-texte').textContent = a.texte;
  $('envoi-retape').value = '';
  $('envoi-resultat').hidden = true;
  $('confirmer-envoi').hidden = false; $('confirmer-envoi').disabled = true;
  $('garder-envoi').hidden = false; $('fermer-envoi').hidden = true;
  ouvrirDialogue($('dialogue-envoi'));
  $('envoi-retape').focus();
});
$('envoi-retape').addEventListener('input', () => {
  const a = etat.envoi;
  $('confirmer-envoi').disabled = !a || $('envoi-retape').value.trim().toLowerCase() !== a.destinataires[0].toLowerCase();
});
surClic($('confirmer-envoi'), async () => {
  const a = etat.envoi; if (!a) return;
  etat.envoi = null;
  $('confirmer-envoi').disabled = true;
  try {
    const r = await api('envoiExecuter', {id: a.brouillon, corps: {jeton: a.jeton, empreinte: a.empreinte, adresse_retapee: $('envoi-retape').value}});
    const copie = r.copie_envoyes === 'faite' ? tx('Copie rangée dans « ') + nomDossier(r.copie_dossier || '') + ' ».'
      : tx('Copie dans « Envoyés » non faite') + (r.copie_motif ? ' (' + (MOTIFS_COPIE[r.copie_motif] || tx('motif inconnu')) + ')' : '')
        + tx(' : le message, lui, est bien parti.');
    $('envoi-resultat').textContent = tx('Message envoyé à ') + r.destinataires.join(', ') + '. ' + copie;
    fermerBrouillon();
  } catch (e) {
    // sans réponse, le message est peut-être parti : même état que « envoi à vérifier »
    if (e.code === 'reseau' || e.code === 'echeance') e = new ErreurApi('envoi_a_verifier', 0);
    if (e.code === 'envoi_a_verifier') fermerBrouillon();   // rouvert depuis la liste, avec ses deux boutons
    if (e.code === 'envoye_en_partie') {
      $('envoi-resultat').textContent = tx('Message parti, mais pas vers toutes les adresses. ') + tx(e.detail || '');
      fermerBrouillon();                         // il est clos côté serveur : rien ne repartira d'ici
    } else $('envoi-resultat').textContent = e.message;
  }
  $('envoi-resultat').hidden = false;
  $('confirmer-envoi').hidden = true; $('garder-envoi').hidden = true; $('fermer-envoi').hidden = false;
  await chargerBrouillons();
});
const MOTIFS_COPIE = {dossier_envoyes_absent: tx('aucun dossier « Envoyés » sur le serveur'), mot_de_passe_attendu: tx('mot de passe attendu'),
  authentification_refusee: tx('identification refusée'), certificat_refuse: tx('certificat refusé'),
  serveur_indisponible: tx('serveur injoignable'), erreur_connecteur: tx('le serveur a refusé la copie')};
surClic($('garder-envoi'), () => { etat.envoi = null; fermerDialogue($('dialogue-envoi')); informer(tx('Rien n’est parti.')); });
surClic($('fermer-envoi'), () => fermerDialogue($('dialogue-envoi')));
async function chargerReglageEnvoi() {
  const r = await api('reglages');
  $('reglage-envoi').checked = r.reglages.envoi === 'active';
}
surClic($('reglage-envoi'), async () => {
  const voulu = $('reglage-envoi').checked;
  let r;
  try { r = await api('reglages', {corps: {envoi: voulu ? 'active' : 'desactive'}}); } catch (e) { $('reglage-envoi').checked = !voulu; throw e; }
  $('reglage-envoi').checked = r.reglages.envoi === 'active';
  informer(r.reglages.envoi === 'active' ? tx('Envoi autorisé : chaque envoi demandera l’aperçu et l’adresse retapée.') : tx('Envoi éteint.'));
});

// --- Navigation -------------------------------------------------------------------------------
const VUES = {
  boite: rafraichirBoite,
  tris: async () => { await chargerReferences(); rendreChoixRegles(); await rendrePlan(); },
  regles: async () => { await chargerReferences(); rendreRegles(); },
  journal: async () => { await chargerReferences(); $('panneau-detail-tri').hidden = true; await chargerJournal(); },
  boites: rafraichirBoites,
  assistant: async () => { await chargerEtat(); await chargerAssistant(); },
  reglages: async () => { await chargerEtat(); await chargerTheme(); await chargerReglagesBoites(); await chargerReglageEnvoi(); },
  brouillons: async () => { await chargerReferences(); await chargerBrouillons(); },
};
function vueCourante() { const v = location.hash.slice(1); return VUES[v] ? v : 'boite'; }
function marquerNav(vue) {
  for (const a of document.querySelectorAll('.nav a')) {
    if (a.dataset.vue === vue && !(vue === 'boite' && etat.boite)) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  }
}
async function afficher(focaliser) {
  const vue = vueCourante();
  etat.confirmationIA = false;
  effacerAnnonces();
  for (const s of document.querySelectorAll('.ecran')) s.hidden = s.dataset.ecran !== vue;
  marquerNav(vue);
  const titre = document.querySelector('#ecran-' + vue + ' h1');
  document.title = (vue === 'boite' ? tx('Courrier') : titre.textContent) + ' · Luz Mail';
  if (focaliser) titre.focus();
  await VUES[vue]();
  if (vue !== 'boite') rendreNavigation();
  suivreActivite();
}
window.addEventListener('hashchange', () => { $('cadre').dataset.colonne = 'liste'; afficher(true).catch(signaler); });
// « Toutes les boîtes » : revient à la boîte unifiée, même si l'écran est déjà celui du courrier.
$('nav-toutes').addEventListener('click', ev => {
  etat.boite = ''; etat.dossier = ''; etat.decalage = 0; etat.curseur = -1; etat.selection.clear();
  $('cadre').dataset.colonne = 'liste';
  if (location.hash === '#boite') {
    ev.preventDefault();
    effacerAnnonces();
    rendreNavigation(); marquerNav('boite');
    chargerMessages().catch(signaler);
  }
});

// --- Clavier ------------------------------------------------------------------------------------
function ouvrirAide() {
  const d = $('aide');
  if (d.showModal) { if (!d.open) d.showModal(); } else d.hidden = false;
}
function echap() {
  if (!$('confirmation-groupe').hidden || !$('confirmation-lecture').hidden) { renoncerApercu(); return true; }
  if ($('dialogue-annulation').open) { etat.annulation = null; fermerDialogue($('dialogue-annulation')); return true; }
  if ($('menu-affichage').open) { $('menu-affichage').open = false; return true; }
  const cadre = $('cadre');
  if (cadre.dataset.colonne === 'lecture') { revenirListe(); return true; }
  if (cadre.dataset.colonne === 'navigation') { cadre.dataset.colonne = 'liste'; return true; }
  if (etat.selection.size) { viderSelection(); return true; }
  if (!$('activite').hidden) { basculerActivite(false); return true; }
  return false;
}
document.addEventListener('keydown', ev => {
  // Aide ouverte : la fenêtre de dialogue gère Échap elle-même ; rien ne bouge derrière elle.
  if ($('aide').open) return;
  if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
  const cible = ev.target || {};
  const nature = String(cible.tagName || '').toUpperCase();
  const saisie = ['INPUT', 'SELECT', 'TEXTAREA'].includes(nature) || cible.isContentEditable;
  if (ev.key === 'Escape') {
    if (saisie && cible.blur) cible.blur();
    if (echap()) ev.preventDefault();
    return;
  }
  if (saisie) return;
  if (ev.key === '?') { ev.preventDefault(); ouvrirAide(); return; }
  if (vueCourante() !== 'boite') return;
  if (ev.key === 'j' || ev.key === 'k') {
    ev.preventDefault();
    effacerAnnonces();
    deplacer(ev.key === 'j' ? 1 : -1).catch(signaler);
  } else if (ev.key === 'Enter' && !['BUTTON', 'A', 'SUMMARY'].includes(nature)) {
    if (etat.curseur >= 0 && etat.liste[etat.curseur]) { ev.preventDefault(); ouvrirMessage(etat.liste[etat.curseur], true).catch(signaler); }
  } else if (ev.key === 'x') {
    const id = etat.liste[etat.curseur];
    if (id) { ev.preventDefault(); basculerSelection(id, !etat.selection.has(id)); }
  } else if (ev.key === '/') {
    ev.preventDefault();
    $('recherche').focus();
  }
});
$('ouvrir-aide').addEventListener('click', ouvrirAide);
// Lien d'évitement : il donne le focus au contenu sans changer d'écran.
document.querySelector('.evitement').addEventListener('click', ev => { ev.preventDefault(); $('principal').focus(); });


// --- Voie B : discussion avec votre clé d'API (contrats/assistant-api.md) ------------------------------------
// Expérimental. Tout texte venu du service passe par el() (textContent) : aucun HTML, aucun lien actif, le domaine
// réel est montré. Un tour par requête ; chaque suite (résultats d'outils) est montrée et ne part que sur le clic
// « Envoyer la suite », avec l'empreinte du corps exact.
const discussion = {apercu: null, enCours: false, arret: false, fournisseurs: [], versionLu: ''};
function ongletPanneau(nom) {
  const d = nom === 'discussion';
  $('corps-discussion').hidden = !d; $('corps-activite').hidden = d;
  $('onglet-discussion').setAttribute('aria-selected', String(d));
  $('onglet-activite').setAttribute('aria-selected', String(!d));
  if (d) chargerDiscussion().catch(signaler);
}
$('onglet-discussion').addEventListener('click', () => ongletPanneau('discussion'));
$('onglet-activite').addEventListener('click', () => ongletPanneau('activite'));
function domaines(texte) {
  const vus = new Set();
  for (const m of String(texte).matchAll(/\b[a-z][a-z0-9+.\-]*:\/\/([^\/\s"'<>]+)/gi)) vus.add(m[1].toLowerCase());
  return [...vus];
}
function bulle(qui, texte, classe) {
  const li = el($('discussion-fil'), 'li', null, 'bulle ' + (classe || ''));
  el(li, 'strong', qui);
  el(li, 'p', texte, 'texte-bulle');
  const d = domaines(texte);
  if (d.length) el(li, 'div', tx('Lien non cliquable. Domaine réel : ') + d.join(', '), 'doux petit');
  if (li.scrollIntoView) li.scrollIntoView({block: 'end'});
  return li;
}
function compteurDiscussion(c, usage) {
  $('discussion-compteur').textContent = tx('Transmis : ') + accord(c.messages_lus, tx('message lu'), tx('messages lus')) + ', '
    + Math.ceil(c.octets_transmis / 1024) + tx(' Kio, ') + accord(c.tours, tx('tour'), tx('tours')) + tx(' sur ') + c.plafonds.tours
    + ', ' + accord(c.appels_outils, tx('appel d’outil'), tx('appels d’outils')) + tx(' sur ') + c.plafonds.appels_outils
    + ', ' + c.jetons + tx(' unités pour cette demande, ') + c.jetons_discussion + tx(' pour la discussion')
    + (c.usage_estime ? tx(', usage non rendu par l’éditeur et compté au pire') : '')
    + (usage ? tx(' (jour : ') + usage.jour + tx(', mois : ') + usage.mois + ')' : '') + tx('. Longueur de réponse : ')
    + c.plafonds.max_tokens + tx(' unités au plus. ') + c.cout;
}
async function chargerDiscussion() {
  const a = await api('api');
  $('discussion-etat').textContent = !a.config ? tx('Clé d’API non saisie : réglez-la dans « Assistant IA ». ') + tx(a.mention)
    : !a.prise_active ? tx('Assistant débranché : branchez-le et confiez au moins une boîte dans l’écran Assistant IA.')
    : tx(a.mention) + tx(' Fournisseur : ') + a.config.fournisseur + ' (' + a.config.hote + ':' + a.config.port + tx('), modèle ') + a.config.modele
      + tx('. Unités aujourd’hui : ') + a.usage.jour + tx(' sur ') + a.plafonds.jetons_jour + tx(' ; par discussion : ')
      + a.plafonds.jetons_discussion + tx(' au plus.');
  $('discussion-preparer').disabled = !a.config || !a.prise_active || discussion.enCours;
}
function montrerApercu(resume, texte, bouton) {
  $('discussion-apercu-resume').textContent = resume;
  $('discussion-apercu-texte').textContent = texte;
  $('discussion-confirmer').textContent = bouton;
  $('discussion-apercu').hidden = false;
}
surEnvoi($('form-discussion'), async () => {
  const texte = $('discussion-texte').value.trim();
  if (!texte) { informer(tx('Écrivez votre message à l’assistant.')); return; }
  let selection = [];
  if ($('discussion-joindre').checked) selection = etat.selection.size ? [...etat.selection] : (etat.messageOuvert ? [etat.messageOuvert] : []);
  const a = await api('discApercu', {corps: {texte, selection: selection.slice(0, 20)}});
  discussion.apercu = Object.assign(a, {texteSaisi: texte});
  montrerApercu(tx(a.mention) + tx(' Vers ') + tx(a.destination) + tx(', modèle ') + a.modele + ' : '
    + accord(a.messages, 'message', 'messages') + ', ' + Math.ceil(a.octets / 1024) + tx(' Kio ajoutés, environ ') + a.jetons_estimes
    + tx(' unités estimées ; envoi complet avec la discussion : ') + Math.ceil(a.octets_prochain_envoi / 1024) + tx(' Kio. ')
    + tx('Le texte des mails part encadré comme contenu de tiers. ') + (a.avertissement ? txNombres(String(a.avertissement)) + ' ' : '')
    + tx(a.conditions) + ' ' + tx(a.cout), a.contenu, tx('Envoyer à l’éditeur'));
});
function montrerSuite(suite) {
  const s = suite;
  discussion.apercu = {suite: true, empreinte: s.empreinte};
  montrerApercu(tx('L’assistant a appelé ') + accord(s.resultats.length, tx('outil'), tx('outils')) + ' : '
    + s.resultats.map(x => x.outil + (x.refus ? tx(' (refusé)') : '') + ', ' + x.octets + tx(' octets')).join(' ; ')
    + tx('. Réponses de Luz Mail, sur vos messages joints seulement : ') + Math.ceil(s.octets_ajoutes / 1024)
    + tx(' Kio en plus ; envoi complet avec la discussion : ') + Math.ceil(s.octets_prochain_envoi / 1024) + tx(' Kio, environ ')
    + s.jetons_estimes + tx(' unités estimées. Rien ne part sans votre clic.'),
    s.resultats.map(x => x.contenu).join('\n\n'), tx('Envoyer la suite'));
}
async function arreterDemande(message) {
  discussion.arret = true;
  discussion.apercu = null; $('discussion-apercu').hidden = true;
  await api('discArreter', {corps: {}});
  finDiscussion();
  informer(message);
}
surClic($('discussion-annuler'), async () => {
  if (discussion.apercu && discussion.apercu.suite) { await arreterDemande(tx('Suite annulée : rien de plus n’est parti.')); return; }
  discussion.apercu = null; $('discussion-apercu').hidden = true; informer(tx('Rien n’est parti.'));
});
surClic($('discussion-arreter'), () => arreterDemande(tx('Arrêté : plus aucun envoi pour cette demande.')));
surClic($('discussion-effacer'), async () => {
  await api('discEffacer', {corps: {}});
  vider($('discussion-fil')); $('discussion-compteur').textContent = '';
});
function finDiscussion() {
  discussion.enCours = false;
  $('discussion-arreter').disabled = true;
  chargerDiscussion().catch(() => {});
}
async function traiterTour(r) {
  if (r.texte) bulle(tx('L’assistant'), r.texte, 'assistant');
  if (r.propositions && r.propositions.length) {
    bulle('Luz Mail', accord(r.propositions.length, tx('proposition déposée'), tx('propositions déposées')) + tx(' : acceptez ou refusez ci-dessous.'), 'systeme');
    await rendrePropositionsDiscussion(r.propositions);
  }
  compteurDiscussion(r.compteur, r.usage);
  if (r.motif) bulle('Luz Mail', txNombres(String(r.motif)), 'systeme');
  if (r.etat === 'suite' && !discussion.arret) montrerSuite(r.suite_apercu);
  else finDiscussion();
}
surClic($('discussion-confirmer'), async () => {
  const a = discussion.apercu;
  if (!a) return;
  discussion.apercu = null; $('discussion-apercu').hidden = true;
  try {
    if (a.suite) { await traiterTour(await api('discContinuer', {corps: {empreinte: a.empreinte}})); return; }
    bulle(tx('Vous'), a.texteSaisi + (a.messages ? ' (+ ' + accord(a.messages, tx('message joint'), tx('messages joints')) + ')' : ''), 'vous');
    $('discussion-texte').value = '';
    discussion.enCours = true; discussion.arret = false;
    $('discussion-arreter').disabled = false; $('discussion-preparer').disabled = true;
    await traiterTour(await api('discDemander', {corps: {jeton: a.jeton, empreinte: a.empreinte}}));
  } catch (e) { finDiscussion(); throw e; }
});
async function rendrePropositionsDiscussion(ids) {
  const p = await api('propositions', {requete: 'statut=proposee'});
  const li = el($('discussion-fil'), 'li', null, 'bulle systeme');
  const ul = el(li, 'ul', null, 'liste-activite');
  for (const x of p.propositions.filter(x => ids.includes(x.id))) rendreProposition(ul, x);
}
// Écran Assistant IA : fournisseur choisi dans une liste (hôtes fixes ; « avancé » = adresse https ou port local
// saisis), clé jamais relue (le champ reste vide), plafonds réglables.
const CHAMPS_PLAFONDS = {max_tokens: 'api-max-tokens', jetons_demande: 'api-jetons-demande',
  jetons_discussion: 'api-jetons-discussion', jetons_jour: 'api-jetons-jour', jetons_mois: 'api-jetons-mois'};
function afficherPlafonds(p, bornes) {
  for (const [k, id] of Object.entries(CHAMPS_PLAFONDS)) {
    $(id).value = p[k];
    if (bornes && bornes[k]) { $(id).min = bornes[k][0]; $(id).max = bornes[k][1]; }
  }
}
async function chargerCleApi() {
  const a = await api('api');
  discussion.fournisseurs = a.fournisseurs; discussion.versionLu = a.version_lu;
  $('api-experimental').textContent = tx(a.mention);
  $('api-ce-qui-part').textContent = tx(a.ce_qui_part) + ' ' + tx(a.cout);
  const s = $('api-fournisseur');
  if (!s.options.length) for (const f of a.fournisseurs) { const o = el(s, 'option', tx(f.nom)); o.value = f.id; }
  if (a.config) {
    s.value = a.config.fournisseur; $('api-modele').value = a.config.modele; $('api-format').value = a.config.format;
    $('api-adresse').value = a.config.fournisseur === 'compatible' ? a.config.adresse : '';
    $('api-port').value = a.config.fournisseur === 'local' ? a.config.port : '';
  }
  conditionsApi();
  afficherPlafonds(a.plafonds, a.plafonds_bornes);
  $('api-etat').textContent = a.config ? tx('Réglé : ') + a.config.fournisseur + tx(' vers ') + a.config.adresse
    + (a.config.cle_requise ? (a.config.cle_rangee === false ? tx(' ; clé absente du coffre, à ressaisir.') : tx(' ; clé rangée.')) : tx(' ; sans clé.'))
    : tx('Aucun fournisseur réglé.');
}
function conditionsApi() {
  const f = discussion.fournisseurs.find(x => x.id === $('api-fournisseur').value);
  $('api-conditions').textContent = f ? tx(f.conditions) : '';
  $('api-destination').textContent = f ? tx('Destination : ') + tx(f.destination) + (f.avance ? tx('. Réglage avancé.') : '.')
    + tx(' Changer de fournisseur ou de destination oublie la clé rangée.') : '';
  $('champ-api-format').hidden = !(f && f.avance);
  $('champ-api-adresse').hidden = !(f && f.id === 'compatible');
  $('champ-api-port').hidden = !(f && f.id === 'local');
}
$('api-fournisseur').addEventListener('change', conditionsApi);
surEnvoi($('form-cle-api'), async () => {
  const f = $('api-fournisseur').value;
  const info = discussion.fournisseurs.find(x => x.id === f);
  const corps = {fournisseur: f, modele: $('api-modele').value.trim(), j_ai_lu: $('api-lu').checked ? discussion.versionLu : ''};
  if (info && info.avance) corps.format = $('api-format').value;
  if (f === 'compatible') corps.adresse = $('api-adresse').value.trim();
  if (f === 'local') corps.port = parseInt($('api-port').value, 10);
  if ($('api-cle').value) corps.cle = $('api-cle').value;
  try { await api('apiConfigurer', {corps}); } finally { $('api-cle').value = ''; }
  await chargerCleApi();
  informer(tx('Réglage enregistré, clé rangée au coffre de cet ordinateur : discutez dans le panneau de droite, onglet « Discussion ».'));
});
surEnvoi($('form-api-plafonds'), async () => {
  const corps = {};
  for (const [k, id] of Object.entries(CHAMPS_PLAFONDS)) corps[k] = parseInt($(id).value, 10);
  const r = await api('apiPlafonds', {corps});
  afficherPlafonds(r.plafonds);
  informer(tx('Plafonds enregistrés.'));
});
surClic($('api-retirer-cle'), async () => {
  const r = await api('apiRetirerCle', {corps: {}});
  await chargerCleApi();
  informer(r.retiree ? tx('Clé retirée du coffre.') : tx('Aucune clé n’était rangée.'));
});

// --- Démarrage ----------------------------------------------------------------------------------
poserTheme(memoire('luz-mail-theme'));
lireAffichage();
poserLargeur(memoire('luz-mail-largeur') || 4);
chargerReferences().then(chargerEtat).then(chargerTheme).then(chargerReglagesBoites).then(() => afficher(false)).catch(signaler);
