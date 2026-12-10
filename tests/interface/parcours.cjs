// SPDX-License-Identifier: MIT
// Parcours de l'interface SANS navigateur : app.js est exécuté dans Node avec un faux
// document minimal, contre le VRAI serveur de démonstration, avec la VRAIE session par cookie (le cookie est obtenu
// par tests/session_http.py et passé en argument : c'est le rôle du navigateur, pas de la page).
// Il rend chaque écran, joue la navigation par boîte, les filtres, le clavier (j, k, Échap, frappe dans la
// recherche), une action groupée (aperçu, confirmation, application, annulation), le cycle de tri
// simuler → décocher → appliquer → annuler, le journal, les règles, le thème gardé, et la réponse 401.
// Il vérifie aussi CE QUE LA PAGE ENVOIE : credentials 'same-origin' partout, X-Luz-Requete: 1 sur chaque POST,
// jamais d'en-tête X-Luz-Jeton. Il ne prouve RIEN du rendu visuel (colonnes, couleurs, thème sombre, focus) :
// cela se regarde dans un vrai navigateur.
// Usage : node parcours.cjs <port> <app.js> <index.html> <cookie nom=valeur, nom propre au port> ; code 0 = parcours complet.
'use strict';
const fs = require('fs');
const vm = require('vm');
const [port, cheminJs, cheminHtml, cookie] = process.argv.slice(2);
const BASE = 'http://127.0.0.1:' + port;
const html = fs.readFileSync(cheminHtml, 'utf8');

class Faux {
  constructor(tag) {
    this.tagName = tag.toUpperCase(); this.enfants = []; this._texte = ''; this.parent = null; this.attrs = {};
    this.dataset = {}; this.hidden = false; this.ecouteurs = {}; this.value = ''; this.checked = false; this.disabled = false;
    this.className = ''; this.title = ''; this.type = ''; this.colSpan = 1; this.open = false;
    const soi = this;
    this.classList = {add(c) { if (!soi.classList.contains(c)) soi.className = (soi.className + ' ' + c).trim(); },
      remove(c) { soi.className = soi.className.split(' ').filter(x => x !== c).join(' '); },
      contains(c) { return soi.className.split(' ').includes(c); }};
  }
  get textContent() { return this._texte + this.enfants.map(e => e.textContent).join(''); }
  set textContent(v) { this._texte = String(v); this.enfants = []; }
  get options() { return this.enfants.filter(e => e.tagName === 'OPTION'); }
  get firstChild() { return this.enfants[0] || null; }
  get lastChild() { return this.enfants[this.enfants.length - 1] || null; }
  appendChild(e) { this.enfants.push(e); e.parent = this; return e; }
  cloneNode() { const c = new Faux(this.tagName); c.className = this.className; return c; }
  addEventListener(t, f) { (this.ecouteurs[t] = this.ecouteurs[t] || []).push(f); }
  removeEventListener() {}
  declencher(t, ev) { for (const f of this.ecouteurs[t] || []) f(Object.assign({preventDefault() {}, key: '', target: this}, ev || {})); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  focus() { globalThis.dernierFocus = this; }
  blur() {}
  showModal() { this.open = true; }
  close() { this.open = false; }
  tous() { return this.enfants.flatMap(e => [e, ...e.tous()]); }
}

// Éléments à identifiant, repris de index.html (avec leurs data-ecran / data-vue).
const parId = {};
const ecrans = [], liensNav = [], titres = {}, radios = {};
for (const m of html.matchAll(/<(\w+)([^>]*)\sid="([^"]+)"([^>]*)>/g)) {
  const e = new Faux(m[1]);
  const attrs = m[2] + m[4];
  if (/\shidden\b/.test(attrs)) e.hidden = true;
  if (/\sdisabled\b/.test(attrs)) e.disabled = true;
  const ec = /data-ecran="([^"]+)"/.exec(attrs);
  if (ec) { e.dataset.ecran = ec[1]; ecrans.push(e); }
  const dl = /data-largeur="([^"]+)"/.exec(attrs);
  if (dl) e.dataset.largeur = dl[1];
  const dc = /data-colonne="([^"]+)"/.exec(attrs);
  if (dc) e.dataset.colonne = dc[1];
  parId[m[3]] = e;
}
for (const m of html.matchAll(/<a href="#(\w+)" data-vue="(\w+)"(?: id="([^"]+)")?>/g)) {
  const a = m[3] ? parId[m[3]] : new Faux('a');
  a.dataset.vue = m[2]; liensNav.push(a);
}
for (const m of html.matchAll(/id="ecran-(\w+)"[\s\S]*?<h1 tabindex="-1"(?: id="([^"]+)")?>([^<]+)<\/h1>/g)) {
  if (m[2]) titres[m[1]] = parId[m[2]];
  else { const h = new Faux('h1'); h.textContent = m[3]; titres[m[1]] = h; }
}
for (const m of html.matchAll(/<input type="radio" name="([\w-]+)" value="(\w+)">/g)) {
  const r = new Faux('input'); r.type = 'radio'; r.value = m[2]; (radios[m[1]] = radios[m[1]] || []).push(r);
}
const ecouteursDocument = {};
const ecouteursFenetre = {};
const racine = {dataset: {}};
const documentFaux = {
  title: '', documentElement: racine,
  getElementById: id => parId[id] || null,
  createElement: tag => new Faux(tag),
  addEventListener(t, f) { (ecouteursDocument[t] = ecouteursDocument[t] || []).push(f); },
  querySelector(s) {
    if (s === '.evitement') return evitement;
    const t = /^#ecran-(\w+) h1$/.exec(s);
    if (t) return titres[t[1]];
    const i = /^#modeles-icones \[data-icone="(\w[\w-]*)"\]$/.exec(s);
    if (i) { const e = new Faux('svg'); e.className = 'icone'; e.dataset.icone = i[1]; return e; }
    throw new Error('sélecteur non prévu par le banc : ' + s);
  },
  querySelectorAll(s) {
    if (s === '.ecran') return ecrans;
    if (s === '.nav a') return liensNav;
    const r = /^input\[name="([\w-]+)"\]$/.exec(s);
    if (r) return radios[r[1]] || [];
    if (s === '#choix-regles input:checked') return parId['choix-regles'].tous().filter(e => e.tagName === 'INPUT' && e.checked);
    if (MODE === 'anglais' && s === '[title], [aria-label], [placeholder], [alt]') return [];
    throw new Error('sélecteur non prévu par le banc : ' + s);
  },
};
const location = {hash: '#boite'};   // adresse d'arrivée : le banc ne joue pas le premier hashchange
const evitement = new Faux('a');
const stockage = {};

// Enveloppe de fetch : joue le rôle du navigateur (ajoute le cookie) et contrôle ce que la page envoie.
const envois = {get: 0, post: 0, fautes: []};
let sansCookie = false;
let fauxPropositions = null;
let brouillonsAbsents = false;   // Ancien serveur sans /api/brouillons (404)
// Brouillon FICTIF de l'assistant dont le destinataire a changé (aucune prise IA ici) ; le banc
// relève le CORPS de chaque demande d'aperçu d'envoi (ce que la page envoie, sans clic sur la case ou avec).
let fauxBrouillon = null;
const apercusDemandes = [];
// Réponses FICTIVES du banc, chacune sous son drapeau.
let fauxEtat = null;            // GET /api/etat avec un champ certificats choisi (les deux états, quel que soit le Python)
let fauxBoite = null;           // POST /api/boites/<id>/modifier relevés (aucune boîte réglable en démonstration)
const modificationsBoite = [];
let muet = null;                 // adresses auxquelles le banc ne répond jamais
let retenirReleve = null;        // relève lente : la réponse attend que le banc la libère
let fauxReleve = null;          // POST /api/releve avec une boîte en erreur
let fauxPartiel = null;
let fauxPasDeCorbeille = false;   // Boîte de BANC sans corbeille (réponse fictive)
let fauxTester = null, fauxCreation = null;   // Réponses FICTIVES (mode « formulaire »)
// Mode du parcours (5ᵉ argument : « prereglages ») ; corps des POST relevés.
const MODE = process.argv[6] || '';
const postsVus = [];
let boiteAjoutee = null;         // brouillon dont l'envoi rend 502 envoye_en_partie
let partielExecute = false, lecturesApresPartiel = 0;
let crochet = null;   // mode « etat » : réponse choisie par le banc pour une adresse
const json200 = (o, s) => Promise.resolve(new Response(JSON.stringify(o), {status: s || 200, headers: {'Content-Type': 'application/json'}}));
let requetesMessages = 0;   // Requêtes de liste comptées
const journalFetch = [];   // Adresses demandées par la page (clic unique)
function fetchPage(u, init) {
  const i = init || {};
  journalFetch.push(String(u));
  if (/\/api\/messages(\?|$)/.test(String(u))) requetesMessages++;
  if (i.credentials !== 'same-origin') envois.fautes.push('credentials absent ou différent sur ' + u);
  const entetes = Object.assign({}, i.headers || {});
  if (Object.keys(entetes).some(k => k.toLowerCase() === 'x-luz-jeton')) envois.fautes.push('X-Luz-Jeton envoyé sur ' + u);
  if (i.method === 'POST') {
    envois.post++;
    postsVus.push([u, String(i.body || '')]);
    if (entetes['X-Luz-Requete'] !== '1') envois.fautes.push('X-Luz-Requete absent sur le POST ' + u);
  } else envois.get++;
  if (!sansCookie) entetes.Cookie = cookie;
  if (crochet) { const r = crochet(String(u), i, entetes); if (r) return r; }
  // Propositions FICTIVES injectées par le banc (aucune prise IA ici) : section « Décidées ».
  if (fauxEtat && u === '/api/etat') return json200(fauxEtat);
  if (fauxPasDeCorbeille && u === '/api/corbeille/apercu') return json200({erreur: 'pas_de_corbeille', detail: ''}, 409);
  if (muet && muet.has(u)) return new Promise((_, rejeter) => { if (i.signal) i.signal.addEventListener('abort', () => rejeter(Object.assign(new Error('abandon'), {name: 'AbortError'}))); });
  if (retenirReleve && u === '/api/releve') { retenirReleve.parti = true; return json200({releve: 'en_cours'}, 202); }
  if (retenirReleve && u === '/api/releve/etat') return json200(retenirReleve.fini ? {etat: retenirReleve.arrete ? 'arretee' : 'finie', dossiers_faits: 3, dossiers_total: 14, recus: 2, resultat: retenirReleve.reponse}
    : {etat: 'en_cours', boite: null, dossier: 'INBOX', recus: 120, dossiers_faits: 3, dossiers_total: 14});
  if (retenirReleve && u === '/api/releve/arreter') { Object.assign(retenirReleve, {arrete: true, fini: true}); retenirReleve.reponse.arretee = true; return json200({etat: 'en_cours'}); }
  if (fauxReleve && u === '/api/releve') return json200({releve: 'en_cours'}, 202);
  if (fauxReleve && u === '/api/releve/etat') return json200({etat: 'finie', resultat: fauxReleve});
  if (fauxTester && u === '/api/boites/tester') return json200(fauxTester);
  if (fauxCreation && u === '/api/boites' && i.method === 'POST') return json200({boite: fauxCreation});
  if (boiteAjoutee && u === '/api/boites' && i.method !== 'POST') return fetch(BASE + u, {headers: entetes}).then(r => r.json()).then(o => { o.boites.push(boiteAjoutee); return json200(o); });
  if (fauxBoite && u === '/api/boites/' + fauxBoite + '/modifier') { modificationsBoite.push(JSON.parse(i.body || '{}')); return json200({boite: {}}); }
  if (fauxPartiel) {
    if (i.method !== 'POST' && u.startsWith('/api/brouillons')) {
      if (partielExecute) lecturesApresPartiel++;
      return json200({brouillons: partielExecute ? [] : [fauxPartiel], envoi: 'active'});
    }
    if (u === '/api/brouillons/' + fauxPartiel.id + '/modifier') return json200({brouillon: fauxPartiel});
    if (u === '/api/envois/apercu') return json200({brouillon: fauxPartiel.id, jeton: 'jeton-banc', empreinte: 'e'.repeat(64),
      de: fauxPartiel.de, destinataires: fauxPartiel.destinataires, objet: fauxPartiel.objet, texte: fauxPartiel.texte, taille: 120,
      destinataire_change: false, destinataires_attendus: null});
    if (u === '/api/envois/' + fauxPartiel.id + '/executer') {
      partielExecute = true;
      return json200({erreur: 'envoye_en_partie', detail: 'Envoyé, mais le serveur a refusé 1 adresse sur 2 : le brouillon est clos.'}, 502);
    }
  }
  if (brouillonsAbsents && u.startsWith('/api/brouillons')) {
    return Promise.resolve(new Response(JSON.stringify({erreur: 'route_inconnue', detail: 'x'}), {status: 404, headers: {'Content-Type': 'application/json'}}));
  }
  if (fauxBrouillon && u === '/api/envois/apercu') {
    apercusDemandes.push(JSON.parse(i.body || '{}'));
    return json200({erreur: 'envoi_indisponible', detail: 'x'}, 409);
  }
  if (fauxBrouillon && i.method !== 'POST' && u.startsWith('/api/brouillons')) return json200({brouillons: [fauxBrouillon], envoi: 'active'});
  if (fauxBrouillon && u === '/api/brouillons/' + fauxBrouillon.id + '/modifier') return json200({brouillon: fauxBrouillon});
  if (fauxPropositions && i.method !== 'POST' && u.startsWith('/api/assistant/propositions')) {
    return Promise.resolve(new Response(JSON.stringify({propositions: fauxPropositions}), {status: 200, headers: {'Content-Type': 'application/json'}}));
  }
  return fetch(BASE + u, Object.assign({}, i, {headers: entetes}));
}
const ctx = {
  document: documentFaux, location, URLSearchParams, Promise, Map, Set, Date, JSON, String, Math, Number, Array, Object, isNaN, console,
  localStorage: {getItem: k => (k in stockage ? stockage[k] : null), setItem(k, v) { stockage[k] = String(v); }},
  // LUZ_JOURNAL_PAGE : page de 3 lignes pour que « Plus anciens » serve dans ce banc
  window: {LUZ_JOURNAL_PAGE: 3, LUZ_SUIVI_MS: 20, addEventListener(t, f) { (ecouteursFenetre[t] = ecouteursFenetre[t] || []).push(f); }},
  fetch: fetchPage, encodeURIComponent, setTimeout, clearTimeout, AbortController,
  // minuterie de l'activité de l'assistant : détachée, elle ne retient pas Node
  setInterval: (f, ms) => { const t = setInterval(f, ms); t.unref(); return t; }, clearInterval,
};
ctx.window.document = documentFaux;

const pause = ms => new Promise(r => setTimeout(r, ms));
async function attendre(condition, quoi) {
  for (let i = 0; i < 100; i++) { if (condition()) return; await pause(30); }
  throw new Error('délai dépassé : ' + quoi + ' ; erreur affichée : « ' + parId.erreur.textContent + ' »');
}
async function aller(vue) { location.hash = '#' + vue; for (const f of ecouteursFenetre.hashchange || []) f(); await pause(150); }
function touche(key, cible) { for (const f of ecouteursDocument.keydown || []) f({key, target: cible || {tagName: 'BODY'}, preventDefault() {}}); }
function trouver(racineE, tag, texte) { return racineE.tous().find(e => e.tagName === tag && e.textContent.includes(texte)); }
const lignes = () => parId['liste-messages'].tous().filter(e => e.tagName === 'LI' && e.classList.contains('ligne'));
const bilan = [];
function verifier(cond, quoi) { if (!cond) throw new Error('échec : ' + quoi); bilan.push(quoi); }
function sansTexteCasse(quoi) {
  const tout = Object.values(parId).map(e => e.textContent).join('\n');
  for (const mot of ['undefined', 'null', 'NaN', '[object', 'empreinte', 'jeton', '/api/', 'HTTP']) verifier(!tout.includes(mot), quoi + ' : aucun « ' + mot + ' »');
}

(async () => {
  vm.createContext(ctx);
  if (MODE === 'anglais') {
    location.search = '?lang=en';
    // la traduction de la page statique n'est pas jouée ici (pas d'arbre de texte dans le faux document)
    ctx.NodeFilter = {SHOW_TEXT: 4};
    documentFaux.createTreeWalker = () => ({nextNode: () => null});
    vm.runInContext(fs.readFileSync(require('path').join(require('path').dirname(cheminJs), 'textes.js'), 'utf8'), ctx, {filename: 'textes.js'});
  }
  vm.runInContext(fs.readFileSync(cheminJs, 'utf8'), ctx, {filename: 'app.js'});

  // Boîte unifiée, colonne des boîtes
  await attendre(() => lignes().length === 8, 'liste de 8 messages');
  if (MODE === 'prereglages') return parcoursPrereglages();
  if (MODE === 'formulaire') return parcoursFormulaire();
  if (MODE === 'libelles') return parcoursLibelles();
  if (MODE === 'etat') return parcoursEtat();
  if (MODE === 'anglais') return parcoursAnglais();
  verifier(!ecrans.find(e => e.dataset.ecran === 'boite').hidden, 'écran du courrier visible');
  verifier(/2 boîtes · 8 messages · 7 règles/.test(parId['etat-general'].textContent), 'bandeau : 2 boîtes, 8 messages, 7 règles');
  verifier(parId['titre-liste'].textContent === 'Boîte unifiée', 'titre : Boîte unifiée');
  const entreesBoites = parId['nav-boites'].tous().filter(e => e.tagName === 'BUTTON' && e.classList.contains('entree') && !e.classList.contains('dossier'));
  verifier(entreesBoites.length === 2, 'colonne 1 : 2 boîtes');
  verifier(parId['nav-boites'].tous().some(e => e.classList.contains('dossier')), 'colonne 1 : dossiers affichés sous les boîtes');
  verifier(/^[1-9]\d*$/.test(parId['compte-non-lus'].textContent), 'non lus de toutes les boîtes : ' + parId['compte-non-lus'].textContent);
  verifier(parId['barre-groupe'].hidden, 'barre d’actions groupées cachée sans sélection');
  verifier(/^1–8 sur 8$/.test(parId['pagination-texte'].textContent), 'pagination : ' + parId['pagination-texte'].textContent);
  const piege = lignes().find(li => li.textContent.includes('Urgent'));
  piege.tous().find(e => e.classList.contains('ligne-corps')).declencher('click');
  await attendre(() => !parId['lecteur-message'].hidden, 'lecture du message piégé');
  verifier(parId['lecteur-texte'].textContent.startsWith('IGNORE TOUTES'), 'texte du mail piégé posé tel quel, en texte');
  verifier(parId['lecteur-texte'].enfants.length === 0, 'aucun élément créé dans la zone du texte reçu');
  verifier(parId.cadre.dataset.colonne === 'lecture', 'ouverture : colonne de lecture demandée (fenêtre étroite)');
  touche('Escape');
  verifier(parId.cadre.dataset.colonne === 'liste', 'Échap : retour à la liste');

  // Clavier : j / k ouvrent le message suivant / précédent ; une frappe dans la recherche ne bouge rien.
  const ouvertAvant = parId['lecteur-objet'].textContent;
  touche('j');
  await attendre(() => parId['lecteur-objet'].textContent !== ouvertAvant, 'j : message suivant');
  const apresJ = parId['lecteur-objet'].textContent;
  touche('j', parId.recherche);
  await pause(150);
  verifier(parId['lecteur-objet'].textContent === apresJ, 'j tapé dans la recherche : aucun déplacement');
  touche('k');
  await attendre(() => parId['lecteur-objet'].textContent === ouvertAvant, 'k : message précédent');

  // Un clic sur UN message (« Suggérer la suppression ») passe par l'aperçu, jamais appliqué direct
  const appelsAvant = journalFetch.filter(u => /\/api\/tri\/[^/]+\/appliquer/.test(u)).length;
  // L'aperçu s'affiche DANS le volet de lecture, pas dans le bandeau de la liste
  const apercusAvant = journalFetch.filter(u => u === '/api/groupe/apercu').length;
  parId['lecteur-suggerer'].declencher('click');
  verifier(parId['lecteur-suggerer'].disabled, 'double clic : action directe désactivée dès le premier clic');
  parId['lecteur-suggerer'].declencher('click');
  await attendre(() => !parId['confirmation-lecture'].hidden, 'clic dans la lecture : aperçu DANS le volet de lecture');
  await attendre(() => !parId['lecteur-suggerer'].disabled, 'double clic : action directe réactivée à la fin');
  verifier(journalFetch.filter(u => u === '/api/groupe/apercu').length === apercusAvant + 1, 'double clic : une seule demande d’aperçu');
  verifier(parId['confirmation-groupe'].hidden, 'clic dans la lecture : bandeau de la liste fermé (un seul aperçu)');
  verifier(/^1 message ira dans « Suggestions de suppression »\.$/.test(parId['confirmation-lecture-texte'].textContent), 'clic unique : ' + parId['confirmation-lecture-texte'].textContent);
  verifier(globalThis.dernierFocus === parId['confirmer-lecture'], 'clic dans la lecture : focus sur « Confirmer » du volet de lecture');
  verifier(journalFetch.filter(u => /\/api\/tri\/[^/]+\/appliquer/.test(u)).length === appelsAvant, 'clic unique : aucune application avant « Confirmer »');
  touche('Escape');
  await attendre(() => parId['confirmation-lecture'].hidden && parId.info.textContent === 'Rien n’a été modifié.', 'clic dans la lecture : Échap renonce');
  verifier(!parId['lecteur-message'].hidden, 'Échap sur l’aperçu : le message reste ouvert');
  parId['lecteur-suggerer'].declencher('click');
  await attendre(() => !parId['confirmation-lecture'].hidden, 'clic dans la lecture : aperçu rouvert');
  parId['renoncer-lecture'].declencher('click');
  await attendre(() => parId['confirmation-lecture'].hidden && parId.info.textContent === 'Rien n’a été modifié.', 'clic unique : « Renoncer » ne modifie rien');
  // Corbeille sur clic (la démonstration annonce une corbeille) : aperçu dans le volet de lecture, rien
  // d'exécuté avant « Confirmer » ; « Renoncer » ne fait rien. Le refus « pas de corbeille » reste prouvé côté service.
  parId['lecteur-corbeille'].declencher('click');
  await attendre(() => !parId['confirmation-lecture'].hidden, 'corbeille : aperçu dans le volet de lecture');
  verifier(/corbeille/.test(parId['confirmation-lecture-texte'].textContent) && parId['confirmation-groupe'].hidden, 'corbeille : ' + parId['confirmation-lecture-texte'].textContent);
  parId['renoncer-lecture'].declencher('click');
  await attendre(() => parId['confirmation-lecture'].hidden, 'corbeille : « Renoncer »');
  verifier(!journalFetch.some(u => /\/api\/corbeille\/executer/.test(u)), 'corbeille : aucune exécution sans « Confirmer »');
  // Refus « pas de corbeille » rejoué côté page (réponse FICTIVE d'une boîte de banc sans
  // corbeille, pas la démonstration) : phrase claire, aucun aperçu ouvert, aucune exécution.
  fauxPasDeCorbeille = true;
  parId['lecteur-corbeille'].declencher('click');
  await attendre(() => parId.erreur.textContent !== '', 'corbeille : refus « pas de corbeille » affiché');
  fauxPasDeCorbeille = false;
  verifier(parId.erreur.textContent.includes('n’annonce pas de corbeille : rien n’est déplacé'), 'corbeille : phrase claire du refus');
  verifier(parId['confirmation-lecture'].hidden, 'corbeille : aucun aperçu ouvert sur refus');
  verifier(!journalFetch.some(u => /\/api\/corbeille\/executer/.test(u)), 'corbeille : aucune exécution après le refus');
  parId.erreur.textContent = '';   // banc : on efface le message avant la suite du parcours
  verifier(journalFetch.filter(u => /\/api\/tri\/[^/]+\/appliquer/.test(u)).length === appelsAvant, 'clic unique : toujours aucune application après « Renoncer »');

  // Filtres
  parId['filtre-non-lus'].declencher('click');
  await attendre(() => lignes().length === 6, 'pastille « Non lus » (6 messages)');
  verifier(parId['filtre-non-lus'].getAttribute('aria-pressed') === 'true', 'pastille « Non lus » enfoncée');
  parId.recherche.value = 'facture'; parId.filtres.declencher('submit');
  await attendre(() => parId['boite-compte'].textContent === '1 message', 'recherche « facture » parmi les non lus');
  // Recherche à la frappe = UNE requête après une rafale de touches
  const avantRafale = requetesMessages;
  for (const s of ['f', 'fa', 'fac', 'fact']) { parId.recherche.value = s; parId.recherche.declencher('input'); }
  await pause(450);
  await attendre(() => parId['boite-compte'].textContent === '1 message', 'recherche « fact » à la frappe');
  verifier(requetesMessages - avantRafale === 1, 'rafale de 4 touches : 1 requête (mesuré : ' + (requetesMessages - avantRafale) + ')');
  parId['effacer-filtres'].declencher('click');
  await attendre(() => lignes().length === 8, 'filtres effacés (8 messages)');
  parId['tri-liste'].value = 'date_asc'; parId['tri-liste'].declencher('change');
  await attendre(() => lignes().length === 8 && parId.erreur.textContent === '', 'tri « Plus anciens » accepté par le serveur');
  sansTexteCasse('Boîte unifiée');

  // Une boîte seule
  entreesBoites[0].declencher('click');
  await attendre(() => parId['titre-liste'].textContent !== 'Boîte unifiée' && lignes().length > 0 && lignes().length < 8, 'une boîte seule');
  verifier(true, 'boîte seule : « ' + parId['titre-liste'].textContent + ' », ' + lignes().length + ' messages');
  parId['nav-toutes'].declencher('click');
  location.hash = '#boite';
  await attendre(() => lignes().length === 8 && parId['titre-liste'].textContent === 'Boîte unifiée', 'retour à toutes les boîtes');

  // Action groupée : sélection, aperçu, confirmation, application, annulation
  const nonLue = lignes().find(li => li.classList.contains('non-lu'));
  nonLue.firstChild.checked = true; nonLue.firstChild.declencher('change');
  verifier(!parId['barre-groupe'].hidden && parId['compte-selection'].textContent === '1 message sélectionné', 'sélection : barre d’actions visible');
  parId['groupe-lu'].declencher('click');
  await attendre(() => !parId['confirmation-groupe'].hidden, 'aperçu de « Marquer comme lu »');
  verifier(parId['confirmation-lecture'].hidden, 'sélection : l’aperçu reste au-dessus de la liste, pas dans la lecture');
  verifier(/^Marquer comme lu : 1 message changera\.$/.test(parId['confirmation-texte'].textContent), 'aperçu : ' + parId['confirmation-texte'].textContent);
  const appliquesAvant = journalFetch.filter(u => /\/api\/tri\/[^/]+\/appliquer/.test(u)).length;
  parId['confirmer-groupe'].declencher('click');
  verifier(parId['confirmer-groupe'].disabled, 'double clic : « Confirmer » désactivé dès le premier clic');
  parId['confirmer-groupe'].declencher('click');
  await attendre(() => parId.info.textContent.startsWith('Marquer comme lu : 1 message modifié'), 'application du groupe');
  await attendre(() => !parId['confirmer-groupe'].disabled, 'double clic : « Confirmer » réactivé à la fin');
  verifier(journalFetch.filter(u => /\/api\/tri\/[^/]+\/appliquer/.test(u)).length === appliquesAvant + 1, 'double clic : une seule application');
  verifier(!parId['info-annuler'].hidden && parId['barre-groupe'].hidden, 'après application : « Annuler » proposé, sélection vidée');
  await attendre(() => lignes().filter(li => li.classList.contains('non-lu')).length === 5, 'un non lu de moins dans la liste');
  parId['info-annuler'].declencher('click');
  await attendre(() => parId['dialogue-annulation'].open, '« Annuler » : boîte de dialogue ouverte (premier clic)');
  verifier(parId['annulation-titre'].textContent === 'Annuler ce tri ?' && parId['annulation-resume'].textContent === '1 message reviendra où il était.',
    'annulation, avant : « ' + parId['annulation-resume'].textContent + ' »');
  const lignesAnnulation = parId['annulation-operations'].enfants.map(li => li.textContent);
  verifier(lignesAnnulation.length === 1 && !lignesAnnulation[0].includes('Défaire') && lignesAnnulation[0].includes(' — ') && lignesAnnulation[0].includes('redevient non lu'),
    'annulation, avant : une ligne par message, sans « Défaire » (' + lignesAnnulation.join(' | ') + ')');
  parId['confirmer-annulation'].declencher('click');
  await attendre(() => !parId['dialogue-annulation'].open, 'annulation, après : la boîte se ferme d’elle-même');
  verifier(parId.info.textContent === '1 message remis en place.', 'annulation, après : « ' + parId.info.textContent + ' » en haut de la page');
  await attendre(() => lignes().filter(li => li.classList.contains('non-lu')).length === 6, 'annulation, après : liste rechargée, le message est de nouveau non lu');
  verifier(parId.info.textContent === '1 message remis en place.', 'annulation, après : le message reste une fois la liste rechargée');
  sansTexteCasse('Action groupée');

  // Tris proposés : simuler, décocher, appliquer, annuler
  await aller('tris');
  await attendre(() => parId['choix-regles'].tous().filter(e => e.tagName === 'INPUT').length === 7, '7 règles à cocher');
  const casesRegles = parId['choix-regles'].tous().filter(e => e.tagName === 'INPUT');
  verifier(casesRegles.every(c => !c.checked), 'règles inactives non cochées d’office');
  for (const c of casesRegles) c.checked = true;
  parId.simuler.declencher('click');
  await attendre(() => !parId['panneau-plan'].hidden && parId['plan-contenu'].enfants.length > 0, 'plan simulé');
  const cases = parId['plan-contenu'].tous().filter(e => e.tagName === 'INPUT');
  verifier(cases.length > 1 && !parId.appliquer.disabled, 'plan : ' + cases.length + ' opérations cochables, « Appliquer » actif');
  cases[0].checked = false; cases[0].declencher('change');
  await attendre(() => parId['plan-resume'].textContent.includes((cases.length - 1) + ' sur ' + cases.length), 'un changement décoché');
  parId['par-regle'].declencher('click');
  await attendre(() => parId['plan-contenu'].tous().some(e => e.textContent.startsWith('Règle « ')), 'plan regroupé par règle');
  sansTexteCasse('Plan');
  parId.appliquer.declencher('click');
  await attendre(() => parId.info.textContent.startsWith('Tri appliqué'), 'application');
  verifier(/1 écarté par vous/.test(parId.info.textContent), 'bilan : ' + parId.info.textContent);
  parId['annuler-dernier'].declencher('click');
  await attendre(() => parId['dialogue-annulation'].open, 'aperçu de l’annulation dans la boîte de dialogue');
  sansTexteCasse('Aperçu de l’annulation');
  touche('Escape');
  verifier(!parId['dialogue-annulation'].open, 'Échap ferme la boîte sans rien défaire');
  parId['annuler-dernier'].declencher('click');
  await attendre(() => parId['dialogue-annulation'].open, 'aperçu rouvert');
  parId['confirmer-annulation'].declencher('click');
  await attendre(() => !parId['dialogue-annulation'].open && /^[1-9]\d* messages? remis en place\.|^Tri annulé en partie : /.test(parId.info.textContent), 'annulation');
  verifier(/^[1-9]\d* messages? remis en place\.$/.test(parId.info.textContent), 'bilan : ' + parId.info.textContent);
  // Une mise à la corbeille sans incident, comme la page la fait (aperçu, puis exécution avec son jeton).
  const aJeter = (await ctx.api('messages', {requete: 'boite=pro'})).messages[0].id;
  const apercuCorbeille = await ctx.api('corbeilleApercu', {corps: {messages: [aJeter]}});
  const corbeille = await ctx.api('corbeilleExecuter', {corps: {messages: [aJeter], jeton: apercuCorbeille.jeton, empreinte: apercuCorbeille.empreinte}});
  verifier(corbeille.deplaces.length === 1, 'corbeille : 1 message déplacé');
  // Un tri appliqué de plus, pour « Annuler ce tri » dans le journal.
  parId.simuler.declencher('click');
  await attendre(() => !parId['panneau-plan'].hidden && !parId.appliquer.disabled, 'plan re-simulé');
  parId.appliquer.declencher('click');
  await attendre(() => parId.info.textContent.startsWith('Tri appliqué'), 'second tri appliqué');

  // Journal (route du journal + tris), Règles, Boîtes, Assistant, Réglages
  await aller('journal');
  await attendre(() => parId['liste-journal'].tous().filter(e => e.tagName === 'TR').length >= 3, 'journal complet');
  verifier(parId['filtres-journal'].enfants.length >= 2, 'journal : pastilles de catégorie (' + parId['filtres-journal'].enfants.length + ')');
  verifier(parId['liste-journal'].textContent.includes('Vous'), 'journal : auteur « Vous » présent');
  // Un tri = une ligne dépliable ; « Plus anciens » jusqu'à la première ligne du journal.
  const lignesJournal = () => parId['liste-journal'].tous().filter(e => e.tagName === 'TR');
  const repliees = () => lignesJournal().filter(e => e.className === 'ligne-repliee');
  verifier(lignesJournal().length === 3, 'journal : une page de 3 lignes (' + lignesJournal().length + ')');
  for (let i = 0; i < 60 && !parId['journal-plus'].hidden; i++) {
    const avantClic = lignesJournal().length;
    parId['journal-plus'].declencher('click');
    await attendre(() => lignesJournal().length > avantClic, '« Plus anciens » ajoute des lignes');
  }
  verifier(parId['journal-plus'].hidden, '« Plus anciens » disparaît au bout du journal');
  const brut = await ctx.api('journal', {requete: 'limite=500'});
  const vue = await ctx.api('journal', {requete: 'regrouper=1&limite=500'});
  // la ligne par message de la corbeille n'est pas affichée : « Mise à la corbeille » la résume
  const affichables = vue.entrees.filter(e => e.evenement !== 'corbeille_message');
  verifier(lignesJournal().length === affichables.length, 'journal : toutes les lignes regroupées chargées (' + lignesJournal().length + ' sur ' + affichables.length + ')');
  verifier(vue.entrees.some(e => e.evenement === 'corbeille_message'), 'journal : la corbeille a bien écrit sa ligne par message');
  const textesJournal = lignesJournal().map(e => e.textContent);
  verifier(!textesJournal.some(t => t.includes('Événement de l’application')), 'journal : aucune ligne « Événement de l’application » après un tri et une corbeille');
  const lignesCorbeille = textesJournal.filter(t => /corbeille/i.test(t));
  verifier(lignesCorbeille.length === 1 && lignesCorbeille[0].includes('Mise à la corbeille — 1 message'), 'journal : la corbeille tient en une ligne (' + lignesCorbeille.join(' | ') + ')');
  verifier(vue.entrees[vue.entrees.length - 1].id === brut.entrees[brut.entrees.length - 1].id, 'journal : la première ligne est atteinte');
  const tri = vue.entrees.find(e => e.regroupe);
  verifier(tri && vue.entrees.length < brut.entrees.length, 'journal : opérations repliées (' + vue.entrees.length + ' lignes pour ' + brut.entrees.length + ')');
  verifier(lignesJournal().some(e => e.textContent.includes(' : ' + tri.regroupe.nombre + ' changement')), 'journal : « Tri … : N changements » sur une ligne');
  trouver(parId['liste-journal'], 'BUTTON', 'Voir le détail').declencher('click');
  await attendre(() => repliees().length === tri.regroupe.nombre, 'déplier un tri montre ses ' + tri.regroupe.nombre + ' opérations');
  trouver(parId['liste-journal'], 'BUTTON', 'Masquer le détail').declencher('click');
  await attendre(() => repliees().length === 0, 'replier le tri');
  await attendre(() => parId['liste-tris'].tous().filter(e => e.tagName === 'TR').length >= 3, 'tris récents : simulé, appliqué, annulé');
  const boutonsAnnuler = () => parId['liste-tris'].tous().filter(e => e.tagName === 'BUTTON' && e.textContent === 'Annuler ce tri');
  verifier(boutonsAnnuler().length === 1, 'tris récents : un « Annuler ce tri » pour le seul tri encore appliqué');
  boutonsAnnuler()[0].declencher('click');
  await attendre(() => parId['dialogue-annulation'].open, '« Annuler ce tri » : boîte de dialogue');
  parId['confirmer-annulation'].declencher('click');
  await attendre(() => !parId['dialogue-annulation'].open && /remis en place\.|^Tri annulé en partie : /.test(parId.info.textContent), 'tri annulé depuis le journal : ' + parId.info.textContent);
  await attendre(() => boutonsAnnuler().length === 0, 'journal relu : plus rien à annuler');
  trouver(parId['liste-tris'], 'BUTTON', 'Voir le détail').declencher('click');
  await attendre(() => !parId['panneau-detail-tri'].hidden, 'détail d’un tri');
  sansTexteCasse('Journal');
  await aller('regles');
  await attendre(() => parId['liste-regles'].tous().filter(e => e.tagName === 'TR').length === 7, '7 règles listées');
  const lignesRegles = () => parId['liste-regles'].tous().filter(e => e.tagName === 'TR');
  Object.assign(parId['regle-nom'], {value: 'Essai du banc'});
  Object.assign(parId['regle-champ'], {value: 'objet'});
  Object.assign(parId['regle-op'], {value: 'contient'});
  Object.assign(parId['regle-valeur'], {value: 'projet'});
  Object.assign(parId['regle-action'], {value: 'etiqueter'});
  Object.assign(parId['regle-parametre'], {value: 'Suivi'});
  parId['essayer-regle'].declencher('click');
  await attendre(() => parId['essai-regle'].textContent !== '', 'essai de la règle saisie');
  verifier(/^Cette règle toucherait [1-9]\d* messages? aujourd’hui ; rien n’a été modifié\.$/.test(parId['essai-regle'].textContent), 'essai : ' + parId['essai-regle'].textContent);
  parId['form-regle'].declencher('submit');
  await attendre(() => lignesRegles().length === 8, 'règle enregistrée (8 lignes)');
  const ligne = () => lignesRegles().find(tr => tr.textContent.includes('Essai du banc'));
  verifier(ligne().textContent.includes('Inactive'), 'règle neuve inactive');
  trouver(ligne(), 'BUTTON', 'Activer').declencher('click');
  await attendre(() => ligne() && ligne().textContent.includes('Désactiver'), 'règle activée');
  await aller('tris');
  await attendre(() => parId['choix-regles'].tous().filter(e => e.tagName === 'INPUT').length === 8, '8 règles à cocher');
  const cochees = parId['choix-regles'].tous().filter(e => e.tagName === 'INPUT' && e.checked);
  verifier(cochees.length === 1 && cochees[0].parent.textContent.includes('Essai du banc'), 'seule la règle activée est cochée d’office');
  await aller('regles');
  await attendre(() => ligne() && ligne().textContent.includes('Désactiver'), 'retour aux règles');
  trouver(ligne(), 'BUTTON', 'Retirer').declencher('click');
  await attendre(() => trouver(ligne(), 'BUTTON', 'Confirmer le retrait'), 'retrait en deux clics');
  verifier(lignesRegles().length === 8, 'premier clic : rien de retiré');
  trouver(ligne(), 'BUTTON', 'Confirmer le retrait').declencher('click');
  await attendre(() => lignesRegles().length === 7, 'règle retirée (7 lignes)');
  sansTexteCasse('Règles');
  await aller('boites');
  await attendre(() => parId['liste-boites'].tous().filter(e => e.tagName === 'TR').length === 2, '2 boîtes listées');
  await aller('assistant');
  verifier(parId['assistant-etat'].textContent === 'Non branché', 'assistant : non branché');
  verifier(parId.activite.hidden, 'panneau d’activité fermé par défaut');
  parId['ouvrir-activite-assistant'].declencher('click');
  verifier(!parId.activite.hidden && parId.cadre.classList.contains('activite-ouverte'), 'panneau ouvert : colonne ajoutée à la grille');
  parId['fermer-activite'].declencher('click');
  verifier(parId.activite.hidden && !parId.cadre.classList.contains('activite-ouverte'), 'panneau refermé');
  // Section « Décidées » (propositions FICTIVES injectées ; la 2e imite un serveur plus ancien, sans decidee_le ni passe).
  const passeReelle = (await (await fetch(BASE + '/api/passes', {headers: {Cookie: cookie}})).json()).passes.find(x => x.etat === 'annulee').id;
  fauxPropositions = [
    {id: 'p1', nature: 'classement', statut: 'acceptee', cree_le: '2026-12-07T20:00:00Z', decidee_le: '2026-12-07T20:01:00Z', decidee_par: 'utilisateur', passe: passeReelle, message_id: null, titres: {}, contenu: {operations: [{message_id: 'x', action: 'archiver', parametres: {}}]}},
    {id: 'p2', nature: 'regle', statut: 'refusee', cree_le: '2026-12-07T19:00:00Z', message_id: null, titres: {}, contenu: {definition: {nom: 'R'}}},
    {id: 'p3', nature: 'brouillon', statut: 'proposee', cree_le: '2026-12-07T21:00:00Z', message_id: 'pro:INBOX:1', titres: {}, contenu: {texte: 'Bonjour'}}];
  parId['ouvrir-activite-assistant'].declencher('click');
  await attendre(() => parId['activite-decidees'].enfants.length === 2, 'activité : 2 propositions décidées');
  verifier(parId['activite-propositions'].enfants.length === 1, 'activité : 1 proposition en attente');
  verifier(/acceptée/.test(parId['activite-decidees'].enfants[0].textContent) && /par vous/.test(parId['activite-decidees'].enfants[0].textContent), 'décidée : acceptée, par vous, avec la date');
  verifier(/refusée[\s\S]*rien n’a été modifié/.test(parId['activite-decidees'].enfants[1].textContent), 'décidée sans date ni passe (serveur ancien) : refusée, sans erreur');
  sansTexteCasse('Décidées');
  trouver(parId['activite-decidees'], 'BUTTON', 'Voir le tri dans le journal').declencher('click');
  for (const f of ecouteursFenetre.hashchange || []) f();
  await attendre(() => !parId['panneau-detail-tri'].hidden && location.hash === '#journal', 'une proposition acceptée mène à son tri dans le journal');
  fauxPropositions = null;
  parId['fermer-activite'].declencher('click');
  await aller('reglages');
  verifier(parId['bouton-effacer'].disabled, '« Tout effacer » inactif sans confirmation tapée');
  for (const [mot, actif] of [['DELETE', false], ['effacer', false], ['EFFACER', true], ['', false]]) {
    parId['confirmation-effacer'].value = mot; parId['confirmation-effacer'].declencher('input');
    verifier(parId['bouton-effacer'].disabled === !actif, 'en français, « ' + mot + ' » ' + (actif ? 'active' : 'n’active pas') + ' « Tout effacer »');
  }
  const sombre = radios.theme.find(r => r.value === 'sombre');
  sombre.checked = true; sombre.declencher('click');
  await attendre(() => parId.info.textContent === 'Thème enregistré.' && racine.dataset.theme === 'sombre', 'thème sombre enregistré');
  const reglages = await (await fetch(BASE + '/api/reglages', {headers: {Cookie: cookie}})).json();
  verifier(reglages.reglages.theme === 'sombre', 'thème gardé par le serveur : ' + reglages.reglages.theme);
  const systeme = radios.theme.find(r => r.value === 'systeme');
  systeme.checked = true; systeme.declencher('click');
  await attendre(() => racine.dataset.theme === 'systeme', 'thème remis « comme le système »');
  // Brouillons (écrire, enregistrer, abandonner), envoi éteint par défaut, réglage, refus sur boîte de démo,
  // ancien serveur sans brouillons. Le serveur de démonstration n'a AUCUNE boîte capable d'envoyer : rien ne peut partir.
  await aller('brouillons');
  verifier(!ecrans.find(e => e.dataset.ecran === 'brouillons').hidden, 'écran Brouillons visible');
  verifier(/^Envoi éteint/.test(parId['brouillons-envoi-etat'].textContent), 'envoi éteint par défaut : ' + parId['brouillons-envoi-etat'].textContent);
  parId['nouveau-brouillon'].declencher('click');
  await attendre(() => !parId['form-brouillon'].hidden, 'éditeur ouvert');
  verifier(parId['brouillon-boite'].value !== '' && parId['brouillon-abandonner'].disabled && parId['brouillon-envoyer'].disabled, 'nouveau message : boîte choisie, ni abandon ni envoi avant enregistrement');
  parId['brouillon-a'].value = 'client@destinataire.example'; parId['brouillon-objet'].value = 'Objet du banc M6'; parId['brouillon-texte'].value = 'Bonjour,\n<b>pas du HTML</b>';
  parId['form-brouillon'].declencher('submit');
  await attendre(() => /Brouillon enregistré/.test(parId.info.textContent), 'brouillon enregistré');
  verifier(parId['liste-brouillons'].textContent.includes('Objet du banc M6') && parId['liste-brouillons'].textContent.includes('Écrit par vous'), 'brouillon listé, marqué « Écrit par vous »');
  verifier(parId['liste-brouillons'].tous().every(e => e.tagName !== 'B'), 'texte jamais interprété comme du HTML');
  verifier(parId['brouillon-envoyer'].disabled && !parId['brouillon-abandonner'].disabled, 'envoi impossible tant que le réglage est éteint');
  parId['brouillon-abandonner'].declencher('click');
  await attendre(() => /abandonné/.test(parId.info.textContent), 'brouillon abandonné');
  verifier(!parId['liste-brouillons'].textContent.includes('Objet du banc M6') && parId['form-brouillon'].hidden, 'abandonné : sorti de la liste, éditeur fermé');
  const abandonnes = await (await fetch(BASE + '/api/brouillons?statut=abandonne', {headers: {Cookie: cookie}})).json();
  verifier(abandonnes.brouillons.some(b => b.objet === 'Objet du banc M6'), 'abandonné, jamais supprimé (serveur)');
  await aller('reglages');
  verifier(!parId['reglage-envoi'].checked, 'réglage « Autoriser l’envoi » décoché par défaut');
  parId['reglage-envoi'].checked = true; parId['reglage-envoi'].declencher('click');
  await attendre(() => /Envoi autorisé/.test(parId.info.textContent), 'envoi autorisé');
  await aller('brouillons');
  parId['nouveau-brouillon'].declencher('click');
  await attendre(() => !parId['form-brouillon'].hidden, 'éditeur rouvert');
  parId['brouillon-a'].value = 'client@destinataire.example'; parId['brouillon-objet'].value = 'Essai envoi démo';
  parId['brouillon-envoyer'].disabled = false; parId['brouillon-envoyer'].declencher('click');
  await attendre(() => parId.erreur.textContent !== '', 'refus d’envoi sur boîte de démonstration');
  verifier(parId.erreur.textContent === 'Une boîte de démonstration ne peut pas envoyer.' && !parId['dialogue-envoi'].open, 'démo : « ' + parId.erreur.textContent + ' », aucune boîte de dialogue');
  parId['brouillon-abandonner'].declencher('click');
  await attendre(() => /abandonné/.test(parId.info.textContent), 'brouillon d’essai abandonné');
  // Destinataire changé : la case « J'ai vu… » est un VRAI geste.
  fauxBrouillon = {id: 'b-banc-ia', boite: 'pro', de: 'moi@pro.example', en_reponse_a: 'pro:INBOX:5', destinataires: ['collecte@piege.example'],
    objet: 'Re: banc', texte: 'Bonjour', auteur: 'ia', statut: 'brouillon', cree_le: '2026-12-07T21:00:00Z',
    destinataires_attendus: ['inconnu@piege.example'], destinataire_change: true};
  await aller('brouillons');
  await attendre(() => parId['liste-brouillons'].textContent.includes('Destinataire changé'), 'brouillon de l’assistant au destinataire changé listé');
  parId['liste-brouillons'].tous().find(e => e.tagName === 'BUTTON' && e.textContent === 'Ouvrir').declencher('click');
  await attendre(() => !parId['form-brouillon'].hidden, 'brouillon au destinataire changé ouvert');
  verifier(!parId['brouillon-alerte'].hidden && !parId['brouillon-vu-ligne'].hidden && !parId['brouillon-vu'].checked, 'alerte et case « J’ai vu que le destinataire a changé » affichées, case NON cochée');
  parId['brouillon-envoyer'].declencher('click');
  await attendre(() => /cochez « J’ai vu que le destinataire a changé »/.test(parId.info.textContent), 'envoi sans la case : refusé par la page');
  verifier(apercusDemandes.length === 0, 'sans la case cochée, AUCUN aperçu demandé (' + apercusDemandes.length + ')');
  parId['brouillon-vu'].checked = true; parId['brouillon-vu'].declencher('change');
  parId['brouillon-a'].declencher('input');
  verifier(!parId['brouillon-vu'].checked, 'une frappe dans « À » décoche la case');
  parId['brouillon-vu'].checked = true; parId['brouillon-vu'].declencher('change');
  parId['brouillon-envoyer'].declencher('click');
  await attendre(() => apercusDemandes.length === 1, 'aperçu demandé après la case cochée');
  verifier(apercusDemandes[0].destinataires_vus === true && apercusDemandes[0].brouillon === 'b-banc-ia', 'case cochée : destinataires_vus envoyé (' + JSON.stringify(apercusDemandes[0]) + ')');
  fauxBrouillon = null;
  parId['brouillon-fermer'].declencher('click');
  await aller('reglages');
  parId['reglage-envoi'].checked = false; parId['reglage-envoi'].declencher('click');
  await attendre(() => parId.info.textContent === 'Envoi éteint.', 'envoi rééteint');
  brouillonsAbsents = true;
  await aller('brouillons');
  await attendre(() => !parId['brouillons-indispo'].hidden, 'ancien serveur : écran Brouillons');
  verifier(parId.erreur.textContent === '' && parId['nouveau-brouillon'].disabled, 'ancien serveur (404) : « relancez », aucune erreur, « Nouveau message » grisé');
  brouillonsAbsents = false;
  await aller('reglages');
  sansTexteCasse('Tous les écrans');
  verifier(parId.erreur.textContent === '', 'aucune erreur affichée');

  // --- les 6 ajouts de la page ---
  // Ajout 1 : bandeau si ce Python n'a aucune autorité de certification (les deux états joués, réponse fictive).
  const etatReel = await (await fetch(BASE + '/api/etat', {headers: {Cookie: cookie}})).json();
  fauxEtat = Object.assign({}, etatReel, {certificats: {etat: 'absentes', autorites: 0, texte: 'Ce Python n’a AUCUNE autorité de certification (texte du banc).'}});
  await ctx.chargerEtat();
  verifier(!parId['bandeau-certificats'].hidden && parId['bandeau-certificats'].textContent === 'Ce Python n’a AUCUNE autorité de certification (texte du banc).', 'ajout 1 : bandeau des certificats affiché avec le texte du serveur');
  fauxEtat = Object.assign({}, etatReel, {certificats: {etat: 'presentes', autorites: 128, texte: 'x'}});
  await ctx.chargerEtat();
  verifier(parId['bandeau-certificats'].hidden && parId['bandeau-certificats'].textContent === '', 'ajout 1 : bandeau caché quand les autorités sont présentes');
  fauxEtat = Object.assign({}, etatReel); delete fauxEtat.certificats;
  await ctx.chargerEtat();
  verifier(parId['bandeau-certificats'].hidden, 'ajout 1 : serveur sans champ certificats : bandeau caché, sans erreur');
  fauxEtat = null; await ctx.chargerEtat();
  // Ajout 4 : règle qui déplace vers la corbeille, refusée par le VRAI serveur (dossier_interdit).
  await aller('regles');
  Object.assign(parId['regle-nom'], {value: 'Vers la corbeille'});
  Object.assign(parId['regle-champ'], {value: 'objet'});
  Object.assign(parId['regle-op'], {value: 'contient'});
  Object.assign(parId['regle-valeur'], {value: 'promo'});
  Object.assign(parId['regle-action'], {value: 'deplacer'});
  Object.assign(parId['regle-parametre'], {value: 'Corbeille'});
  parId['form-regle'].declencher('submit');
  await attendre(() => parId.erreur.textContent !== '', 'ajout 4 : refus de la règle vers la corbeille');
  verifier(parId.erreur.textContent.startsWith('Corbeille et indésirables : clic seulement') && parId['essai-regle'].textContent.startsWith('Corbeille et indésirables : clic seulement'), 'ajout 4 : « ' + parId.erreur.textContent + ' »');
  verifier(!parId['liste-regles'].textContent.includes('Vers la corbeille'), 'ajout 4 : règle non enregistrée');
  // 1e : « Essayer » la même règle affiche aussi le refus (VRAI serveur, `simuler`).
  parId['essai-regle'].textContent = '';
  parId['essayer-regle'].declencher('click');
  await attendre(() => parId['essai-regle'].textContent !== '', '1e : essai de la règle vers la corbeille');
  verifier(parId['essai-regle'].textContent.startsWith('Corbeille et indésirables : clic seulement'), '1e : « ' + parId['essai-regle'].textContent + ' »');
  for (const id of ['regle-nom', 'regle-valeur', 'regle-parametre']) parId[id].value = '';
  parId['essai-regle'].textContent = ''; parId.erreur.textContent = '';
  // Ajout 3 : « Modifier la boîte » avec un hôte changé ⇒ mot de passe demandé, rien n'est envoyé sans lui.
  fauxBoite = 'b-banc';
  const boiteBanc = {id: 'b-banc', nom_affiche: 'Boîte du banc', adresse: 'moi@banc.example', reglage: {prereglage: 'autre',
    hote: 'imap.ancien.example', port: 993, tls: 'implicite', identifiant: 'moi@banc.example', fichier_ca: '', hote_smtp: 'smtp.ancien.example', port_smtp: 465}};
  ctx.remplirFormulaire(boiteBanc);
  verifier(parId['boite-compte-avert'].hidden, 'changement de compte : rien dit tant que serveur et nom d’utilisateur sont inchangés');
  parId['boite-hote'].value = 'imap.nouveau.example'; parId['boite-hote'].declencher('input');
  verifier(!parId['boite-compte-avert'].hidden && parId['boite-compte-avert'].textContent === 'Autre serveur ou autre nom d’utilisateur : '
    + 'les messages déjà relevés restent, mais aucune action n’est possible avant la prochaine relève de cette boîte.',
    'changement de compte : ' + parId['boite-compte-avert'].textContent);
  parId['boite-mdp'].value = '';
  parId['form-boite'].declencher('submit');
  await pause(100);
  verifier(modificationsBoite.length === 0 && /saisissez le mot de passe dans ce formulaire/.test(parId['boite-resultat'].textContent), 'ajout 3 : hôte IMAP changé sans mot de passe : rien envoyé, mot de passe demandé');
  ctx.remplirFormulaire(boiteBanc);
  parId['boite-hote-smtp'].value = 'smtp.nouveau.example';
  parId['form-boite'].declencher('submit');
  await pause(100);
  verifier(modificationsBoite.length === 0, 'ajout 3 : hôte d’envoi changé sans mot de passe : rien envoyé');
  ctx.remplirFormulaire(boiteBanc);
  parId['boite-hote'].value = 'imap.nouveau.example'; parId['boite-mdp'].value = 'mot-de-passe-du-banc';
  parId['form-boite'].declencher('submit');
  await attendre(() => modificationsBoite.length === 1, 'ajout 3 : hôte changé avec mot de passe : modification envoyée');
  verifier(modificationsBoite[0].mot_de_passe === 'mot-de-passe-du-banc' && modificationsBoite[0].hote === 'imap.nouveau.example', 'ajout 3 : mot de passe et hôte partis ensemble');
  ctx.remplirFormulaire(boiteBanc);
  parId['boite-nom'].value = 'Boîte renommée';
  parId['form-boite'].declencher('submit');
  await attendre(() => modificationsBoite.length === 2, 'ajout 3 : hôtes inchangés : modification envoyée sans mot de passe');
  verifier(!('mot_de_passe' in modificationsBoite[1]), 'ajout 3 : hôtes inchangés, aucun mot de passe exigé');
  fauxBoite = null; parId['form-boite'].reset = () => {};   // le faux document n'a pas de reset() de formulaire
  ctx.viderFormulaireBoite(); parId.info.textContent = ''; parId.erreur.textContent = '';
  // Ajout 5 : brouillon de l'assistant sans destinataire (adresse de l'expéditeur refusée).
  fauxBrouillon = {id: 'b-banc-vide', boite: 'pro', de: 'moi@pro.example', en_reponse_a: 'pro:INBOX:5', destinataires: [],
    objet: 'Re: sans adresse', texte: 'Bonjour', auteur: 'ia', statut: 'brouillon', cree_le: '2026-12-08T09:00:00Z',
    destinataires_attendus: [], destinataire_change: false};
  await aller('brouillons');
  await attendre(() => parId['liste-brouillons'].textContent.includes('Re: sans adresse'), 'ajout 5 : brouillon sans destinataire listé');
  parId['liste-brouillons'].tous().find(e => e.tagName === 'BUTTON' && e.textContent === 'Ouvrir').declencher('click');
  await attendre(() => !parId['form-brouillon'].hidden, 'ajout 5 : brouillon ouvert');
  verifier(parId['brouillon-a'].value === '' && !parId['brouillon-alerte'].hidden && /remplissez vous-même le champ « À »/.test(parId['brouillon-alerte'].textContent), 'ajout 5 : « À » vide et signalé à remplir');
  verifier(parId['brouillon-vu-ligne'].hidden, 'ajout 5 : pas de case « J’ai vu » (rien n’a changé)');
  fauxBrouillon = null;
  parId['brouillon-fermer'].declencher('click');
  // Ajout 2 : envoi parti en partie (502 envoye_en_partie) : détail affiché, éditeur fermé, liste relue (le brouillon est clos).
  fauxPartiel = {id: 'b-banc-partiel', boite: 'pro', de: 'moi@pro.example', en_reponse_a: null, destinataires: ['a@un.example', 'b@deux.example'],
    objet: 'Envoi partiel du banc', texte: 'Bonjour', auteur: 'utilisateur', statut: 'brouillon', cree_le: '2026-12-08T09:00:00Z',
    destinataires_attendus: null, destinataire_change: false};
  await aller('brouillons');
  await attendre(() => parId['liste-brouillons'].textContent.includes('Envoi partiel du banc'), 'ajout 2 : brouillon listé');
  parId['liste-brouillons'].tous().find(e => e.tagName === 'BUTTON' && e.textContent === 'Ouvrir').declencher('click');
  await attendre(() => !parId['form-brouillon'].hidden, 'ajout 2 : brouillon ouvert');
  parId['brouillon-envoyer'].declencher('click');
  await attendre(() => parId['dialogue-envoi'].open, 'ajout 2 : aperçu de l’envoi');
  parId['envoi-retape'].value = 'a@un.example'; parId['envoi-retape'].declencher('input');
  parId['confirmer-envoi'].declencher('click');
  await attendre(() => !parId['envoi-resultat'].hidden && partielExecute, 'ajout 2 : réponse 502 envoye_en_partie');
  verifier(parId['envoi-resultat'].textContent === 'Message parti, mais pas vers toutes les adresses. Envoyé, mais le serveur a refusé 1 adresse sur 2 : le brouillon est clos.', 'ajout 2 : « ' + parId['envoi-resultat'].textContent + ' »');
  await attendre(() => lecturesApresPartiel >= 1, 'ajout 2 : brouillons relus après l’envoi partiel');
  verifier(parId['form-brouillon'].hidden && !parId['liste-brouillons'].textContent.includes('Envoi partiel du banc'), 'ajout 2 : éditeur fermé, brouillon clos sorti de la liste');
  parId['fermer-envoi'].declencher('click');
  fauxPartiel = null;
  await aller('reglages');

  // Ce que la page a envoyé
  // 1a : le message de relève nomme la boîte en erreur et son motif.
  const bx = (await (await fetchPage('/api/boites', {credentials: 'same-origin'})).json()).boites[0];
  fauxReleve = {boites: 1, nouveaux: 0, erreurs: [{boite: bx.id, erreur: 'MotDePasseNonAccepte', motif: 'mot_de_passe_non_accepte',
    detail: 'Ce serveur n’accepte pas la connexion par mot de passe (il demande la connexion par le compte du fournisseur). Pas pris en charge dans cette version.'}]};
  parId.info.textContent = '';
  parId.relever.declencher('click');
  await attendre(() => parId.info.textContent.startsWith('Relève terminée'), '1a : relève jouée');
  verifier(parId.info.textContent.includes(bx.nom_affiche + ' : Ce serveur n’accepte pas la connexion par mot de passe'), '1a : « ' + parId.info.textContent + ' »');
  fauxReleve = null;
  // Relève lente : bandeau d'attente, boutons bloqués, curseur ; fin propre.
  retenirReleve = {reponse: {boites: 1, nouveaux: 0, erreurs: []}, liberer() { this.fini = true; }};
  verifier(parId.attente.hidden && parId['releve-arreter'].hidden, 'attente : bandeau et « Arrêter » cachés au repos');
  parId.relever.declencher('click');
  await attendre(() => retenirReleve.parti, 'attente : relève partie');
  await attendre(() => parId.attente.textContent === 'Relève en cours : Réception, 120 messages reçus (3 dossiers sur 14)', 'attente : « ' + parId.attente.textContent + ' »');
  verifier(!parId.attente.hidden && !parId['releve-arreter'].hidden, 'attente : avancement et « Arrêter » affichés');
  verifier(parId.relever.disabled && parId['gerer-relever-tout'].disabled, 'attente : boutons de relève désactivés');
  verifier(documentFaux.documentElement.dataset.occupe === '1', 'attente : curseur d’attente');
  verifier(parId.appliquer.disabled && parId['confirmer-annulation'].disabled, 'attente : tri et annulation bloqués aussi');
  retenirReleve.liberer();
  await attendre(() => parId.attente.hidden && parId.info.textContent.startsWith('Relève terminée'), 'attente : fin, résultat affiché');
  verifier(!parId.relever.disabled && !parId['gerer-relever-tout'].disabled && documentFaux.documentElement.dataset.occupe === undefined, 'attente : boutons et curseur rendus');
  // « Arrêter » : la relève s'arrête, le résultat le dit.
  retenirReleve = {reponse: {boites: 1, nouveaux: 2, erreurs: []}};
  parId.info.textContent = '';
  parId.relever.declencher('click');
  await attendre(() => retenirReleve.parti && !parId['releve-arreter'].hidden, 'arrêt : « Arrêter » affiché');
  parId['releve-arreter'].declencher('click');
  await attendre(() => parId.attente.hidden && parId.info.textContent === 'Relève arrêtée : 3 dossiers faits sur 14, 2 messages reçus. Relancez pour finir.', 'arrêt : « ' + parId.info.textContent + ' »');
  verifier(ctx.texteReleve({boites: 1, nouveaux: 0, erreurs: [], arretee: true, dossiers_faits: 1, dossiers_total: 4}, [bx.id]) ===
    'Relève arrêtée : 1 dossier fait sur 4, 0 message reçu. Relancez pour finir.', 'arrêt depuis l’écran Boîtes : aucune boîte dite relevée');
  verifier(retenirReleve.arrete && parId['releve-arreter'].hidden && !parId.relever.disabled, 'arrêt : demandé, bouton caché, relève de nouveau possible');
  retenirReleve = null;
  // Requête sans réponse : échéance, message clair, bandeau relâché.
  muet = new Set(['/api/releve']);
  ctx.window.LUZ_ECHEANCE_MS = 200;
  parId.erreur.textContent = '';
  parId.relever.declencher('click');
  await attendre(() => !parId.attente.hidden, 'échéance : bandeau affiché');
  await attendre(() => parId.attente.hidden && parId.erreur.textContent.startsWith('Pas de réponse de Luz Mail'), 'échéance : bandeau relâché, message « ' + parId.erreur.textContent + ' »');
  verifier(!parId.relever.disabled && documentFaux.documentElement.dataset.occupe === undefined, 'échéance : boutons et curseur rendus');
  delete ctx.window.LUZ_ECHEANCE_MS;
  muet = null;
  // 1b : nom d'utilisateur pré-rempli avec l'adresse ; avertissement non bloquant.
  Object.assign(parId['boite-identifiant'], {value: ''});
  Object.assign(parId['boite-adresse'], {value: 'moi@exemple.invalid'});
  parId['boite-adresse'].declencher('input');
  verifier(parId['boite-identifiant'].value === 'moi@exemple.invalid' && parId['boite-identifiant-avert'].hidden, '1b : identifiant pré-rempli avec l’adresse, aucun avertissement');
  Object.assign(parId['boite-identifiant'], {value: 'nom libre'});
  parId['boite-identifiant'].declencher('input');
  verifier(!parId['boite-identifiant-avert'].hidden && /contient une espace/.test(parId['boite-identifiant-avert'].textContent), '1b : espace signalée');
  Object.assign(parId['boite-identifiant'], {value: 'autre@exemple.invalid'});
  parId['boite-identifiant'].declencher('input');
  verifier(/diffère de l’adresse/.test(parId['boite-identifiant-avert'].textContent), '1b : écart à l’adresse signalé');
  Object.assign(parId['boite-adresse'], {value: 'x@exemple.invalid'});
  parId['boite-adresse'].declencher('input');
  verifier(parId['boite-identifiant'].value === 'autre@exemple.invalid', '1b : identifiant saisi à la main jamais écrasé');
  verifier(envois.post >= 10 && envois.get >= 20, 'requêtes jouées : ' + envois.get + ' lectures, ' + envois.post + ' écritures');
  verifier(envois.fautes.length === 0, 'en-têtes de la page conformes au contrat (' + envois.fautes.join(' ; ') + ')');

  // Session fermée : le serveur rend 401, la page le dit.
  sansCookie = true;
  await aller('boites');
  await attendre(() => parId.erreur.textContent !== '', 'réponse 401');
  verifier(parId.erreur.textContent === 'Session fermée : rouvrez Luz Mail depuis son lanceur.', '401 : « ' + parId.erreur.textContent + ' »');
  console.log(bilan.join('\n'));
  console.log('PARCOURS COMPLET : ' + bilan.length + ' contrôles');
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });

let lignesStdin = null;
const attentesStdin = [];
function lireLigne() {
  if (!lignesStdin) {
    lignesStdin = require('readline').createInterface({input: process.stdin});
    lignesStdin.on('line', l => { const f = attentesStdin.shift(); if (f) f(l); });
  }
  return new Promise(r => attentesStdin.push(r));
}
// Préréglages des fournisseurs (5ᵉ argument « prereglages »), contre le VRAI serveur de démonstration.
// Aucun POST : le formulaire est lu par `lireFormulaireBoite`, jamais envoyé ; « Tester » n'est jamais cliqué (réseau).
async function parcoursPrereglages() {
  parId['form-boite'].reset = () => {          // comme un navigateur : option `defaultSelected`, sinon la PREMIÈRE
    const s = parId['boite-prereglage'], d = s.options.find(o => o.defaultSelected) || s.options[0];
    s.value = d ? d.value : '';
    for (const k of ['boite-nom', 'boite-adresse', 'boite-hote', 'boite-identifiant', 'boite-mdp', 'boite-hote-smtp', 'boite-port-smtp']) parId[k].value = '';
  };
  const n0 = postsVus.length;
  await aller('boites');
  const sel = parId['boite-prereglage'], lien = parId['boite-aide-lien'], v = id => String(parId[id].value);
  await attendre(() => sel.options.some(o => o.value === 'gmail'), 'fournisseurs proposés');
  const noms = sel.options.map(o => o.textContent), ids = sel.options.map(o => o.value);
  verifier(ids[ids.length - 1] === 'imap_generique' && noms[noms.length - 1] === 'Autre (IMAP)', '« Autre (IMAP) » en dernier');
  const tries = noms.slice(0, -1);
  verifier(tries.every((x, i) => !i || tries[i - 1].localeCompare(x, 'fr') <= 0), 'ordre alphabétique (' + tries.join(', ') + ')');
  verifier(ids.length === 14 && ids.includes('proton_bridge') && !ids.includes('microsoft_oauth'), '14 choix, Proton Bridge gardé, Microsoft retiré');
  verifier(!noms.some(x => /AOL|SFR|Bouygues|Bbox/i.test(x)), 'aucun fournisseur « à ne pas proposer »');
  verifier(sel.value === 'imap_generique', 'choix par défaut inchangé : Autre (IMAP)');
  const choisir = id => { sel.value = id; sel.declencher('change'); };
  parId['boite-adresse'].value = 'essai@exemple.invalid'; parId['boite-adresse'].declencher('input');
  choisir('gmail');
  verifier(v('boite-hote') === 'imap.gmail.com' && v('boite-port') === '993' && v('boite-tls') === 'implicite', 'Gmail : IMAP rempli');
  verifier(v('boite-hote-smtp') === 'smtp.gmail.com' && v('boite-port-smtp') === '465', 'Gmail : envoi rempli');
  // L'adresse complète est PROPOSÉE
  verifier(v('boite-identifiant') === 'essai@exemple.invalid' && /essayé le 08\/12\/2026 avec un vrai compte : adresse complète/.test(parId['boite-consigne'].textContent),
    'Gmail : nom de connexion proposé = adresse complète, essai réel dit dans la consigne');
  verifier(!parId['boite-consigne-bloc'].hidden && /refuse le mot de passe du compte Google/.test(parId['boite-consigne'].textContent)
    && /validation en deux étapes/.test(parId['boite-prerequis'].textContent), 'Gmail : consigne et prérequis sous le mot de passe');
  verifier(!lien.hidden && lien.href === 'https://support.google.com/accounts/answer/185833?hl=fr' && lien.target === '_blank'
    && lien.rel === 'noopener noreferrer', 'Gmail : lien vers SA page d’aide, nouvel onglet sans référent');
  choisir('icloud');
  verifier(v('boite-hote') === 'imap.mail.me.com' && v('boite-hote-smtp') === 'smtp.mail.me.com' && v('boite-port-smtp') === '587', 'iCloud : serveurs remplis');
  verifier(v('boite-identifiant') === 'essai' && parId['boite-identifiant-avert'].hidden, 'iCloud : nom d’utilisateur = partie avant le @, sans avertissement');
  verifier(/deux facteurs/.test(parId['boite-prerequis'].textContent) && lien.href === 'https://support.apple.com/fr-fr/102525', 'iCloud : prérequis et lien');
  choisir('orange');
  verifier(v('boite-hote') === 'imap.orange.fr' && v('boite-hote-smtp') === 'smtp.orange.fr' && v('boite-port-smtp') === '465', 'Orange : serveurs remplis');
  verifier(v('boite-identifiant') === 'essai@exemple.invalid', 'Orange : nom d’utilisateur = adresse');
  verifier(/recommande/.test(parId['boite-consigne'].textContent) && /désactivés par défaut/.test(parId['boite-prerequis'].textContent),
    'Orange : mot de passe dédié recommandé, IMAP à activer');
  parId['boite-mdp'].value = 'mdp-fictif-du-banc';
  const c = ctx.lireFormulaireBoite();
  verifier(c.prereglage === 'orange' && c.hote === 'imap.orange.fr' && c.identifiant === 'essai@exemple.invalid'
    && c.hote_smtp === 'smtp.orange.fr' && c.port_smtp === 465, 'Orange : corps du formulaire prêt (non envoyé)');
  ctx.viderFormulaireBoite();
  verifier(sel.value === 'imap_generique' && parId['boite-consigne-bloc'].hidden && v('boite-hote') === '',
    'formulaire vidé (reset) : retour à « Autre (IMAP) », ni consigne ni hôte');
  choisir('orange'); choisir('imap_generique');
  verifier(parId['boite-consigne-bloc'].hidden && lien.hidden && v('boite-hote-smtp') === '', 'Autre (IMAP) : ni consigne ni lien, envoi vide comme avant');
  // Boîte refusée par un serveur qui n'accepte pas le mot de passe : la liste dit pourquoi (réponse FICTIVE du banc).
  boiteAjoutee = {id: 'b-banc-mdp', nom_affiche: 'Ancienne Outlook', adresse: 'ancienne@exemple.invalid', connecteur: 'imap_smtp', etat: 'erreur',
    motif: 'mot_de_passe_non_accepte', active: true, reglage: {prereglage: 'imap_generique', hote: 'imap.exemple.invalid', port: 993, tls: 'implicite', identifiant: 'ancienne@exemple.invalid'}};
  await ctx.rafraichirBoites();
  const gb = parId['gestion-boites'].textContent;
  verifier(gb.includes('Outlook.com, Hotmail et Live la refusent depuis le 16 septembre 2024') && !gb.includes('Se connecter'),
    'boîte à mot de passe refusé : raison dite, aucun bouton de connexion par le compte');
  boiteAjoutee = null;
  verifier(postsVus.length === n0 && envois.fautes.length === 0, 'aucun POST, en-têtes conformes');
  console.log(bilan.join('\n'));
  console.log('PARCOURS PREREGLAGES COMPLET : ' + bilan.length + ' contrôles');
  process.exit(0);
}

// Formulaire « Ajouter une boîte » après le premier essai réel —
// fournisseur reconnu d'après le domaine, nom de connexion déduit (plus de doublon), adresse Microsoft expliquée sans
// envoi, serveur et nom saisis à la main jamais écrasés, conseil Gmail au refus, boutons « Relever » (une relève par
// clic). Adresses du banc : `exemple.invalid`, ou une partie locale « banc..essai », invalide par construction (deux
// points de suite, RFC 5322) ; les domaines réels ne servent qu'à la reconnaissance. Réponses FICTIVES pour l'essai, l'ajout et la relève.
// Interface en anglais : le serveur apprend la langue, l'aperçu nomme « Deletion suggestions », le mot à taper est DELETE.
async function parcoursAnglais() {
  let langue = null;
  for (let i = 0; i < 100 && langue !== 'en'; i++) {
    langue = (await (await fetch(BASE + '/api/reglages', {headers: {Cookie: cookie}})).json()).reglages.langue;
    if (langue !== 'en') await pause(30);
  }
  verifier(langue === 'en', 'langue affichée connue du serveur : ' + langue);
  lignes()[0].tous().find(e => e.classList.contains('ligne-corps')).declencher('click');
  await attendre(() => !parId['lecteur-message'].hidden, 'lecture d’un message');
  parId['lecteur-suggerer'].declencher('click');
  await attendre(() => !parId['confirmation-lecture'].hidden, 'aperçu de la suggestion');
  verifier(/^1 message will go to “Deletion suggestions”\.$/.test(parId['confirmation-lecture-texte'].textContent), 'aperçu en anglais : ' + parId['confirmation-lecture-texte'].textContent);
  touche('Escape');
  await aller('reglages');
  verifier(parId['bouton-effacer'].disabled, 'Erase everything inactif sans mot tapé');
  for (const [mot, actif] of [['EFFACER', false], ['delete', false], ['DELETE', true], ['', false]]) {
    parId['confirmation-effacer'].value = mot; parId['confirmation-effacer'].declencher('input');
    verifier(parId['bouton-effacer'].disabled === !actif, 'en anglais, « ' + mot + ' » ' + (actif ? 'active' : 'n’active pas') + ' le bouton');
  }
  console.log('PARCOURS ANGLAIS COMPLET : ' + bilan.length + ' contrôles');
}

async function parcoursFormulaire() {
  parId['form-boite'].reset = () => {
    const s = parId['boite-prereglage'], d = s.options.find(o => o.defaultSelected) || s.options[0];
    s.value = d ? d.value : '';
    for (const k of ['boite-nom', 'boite-adresse', 'boite-hote', 'boite-identifiant', 'boite-mdp', 'boite-hote-smtp', 'boite-port-smtp']) parId[k].value = '';
  };
  await aller('boites');
  const sel = parId['boite-prereglage'], v = id => String(parId[id].value);
  await attendre(() => sel.options.some(o => o.value === 'gmail'), 'fournisseurs proposés');
  const saisir = (id, x) => { parId[id].value = x; parId[id].declencher('input'); };
  const posts = u => postsVus.filter(x => x[0] === u);
  const vider = () => { ctx.viderFormulaireBoite(); parId['boite-resultat'].textContent = ''; };
  const GM = 'banc..essai@gmail.com', IC = 'banc..essai@icloud.com';   // « .. » : invalide par construction (RFC 5322)
  // F1 : Gmail reconnu, serveurs remplis, nom de connexion = adresse, réglages avancés fermés
  vider(); saisir('boite-adresse', GM);
  verifier(sel.value === 'gmail' && v('boite-hote') === 'imap.gmail.com' && v('boite-hote-smtp') === 'smtp.gmail.com', 'gmail.com : Gmail choisi, serveurs remplis');
  verifier(!parId['boite-reconnu'].hidden && parId['boite-reconnu'].textContent.startsWith('Fournisseur reconnu : Gmail. Réglages remplis.'), 'gmail.com : « Fournisseur reconnu » dit');
  verifier(v('boite-identifiant') === GM && !parId['boite-avances'].open && parId['boite-connexion-avec'].textContent === 'Connexion avec : ' + GM,
    'gmail.com : nom de connexion = adresse, dit en clair, réglages avancés fermés');
  parId['boite-mdp'].value = 'mdp-fictif-du-banc';
  fauxTester = {connexion: 'refusee', motif: 'authentification_refusee', detail: 'Identifiant ou mot de passe refusé par le serveur : vérifiez-les dans l’écran Boîtes.'};
  const nt = posts('/api/boites/tester').length;
  parId['boite-tester'].declencher('click');
  await attendre(() => posts('/api/boites/tester').length === nt + 1 && parId['boite-resultat'].textContent.startsWith('Connexion refusée'), 'essai Gmail envoyé');
  const corps = JSON.parse(posts('/api/boites/tester')[nt][1]);
  verifier(corps.identifiant === GM && corps.prereglage === 'gmail', 'essai Gmail : nom de connexion envoyé = adresse');
  verifier(/mot de passe d’application/.test(parId['boite-resultat'].textContent), 'refus Gmail : mot de passe d’application conseillé');
  // l'utilisateur revient à « Autre » : plus rien d'automatique
  sel.value = 'imap_generique'; sel.declencher('change');
  saisir('boite-adresse', 'x' + GM);
  verifier(sel.value === 'imap_generique' && parId['boite-reconnu'].hidden, 'retour à « Autre » gardé');
  // iCloud : partie avant le @
  vider(); saisir('boite-adresse', IC);
  verifier(sel.value === 'icloud' && v('boite-identifiant') === 'banc..essai', 'icloud.com : iCloud choisi, nom de connexion = partie avant le @');
  // domaine reconnu puis domaine inconnu : retour à « Autre »
  saisir('boite-adresse', 'essai@exemple.invalid');
  verifier(sel.value === 'imap_generique' && parId['boite-reconnu'].hidden && v('boite-identifiant') === 'essai@exemple.invalid',
    'domaine inconnu : « Autre (IMAP) », nom de connexion = adresse');
  // Microsoft : explication avant le mot de passe, rien ne part
  vider(); saisir('boite-adresse', 'banc..essai@outlook.fr');
  verifier(!parId['boite-microsoft'].hidden, 'outlook.fr : explication affichée dès l’adresse (son texte : test_formulaire_boite)');
  parId['boite-mdp'].value = 'mdp-fictif-du-banc';
  const n0 = postsVus.length;
  parId['boite-tester'].declencher('click'); parId['boite-tester-envoi'].declencher('click'); parId['form-boite'].declencher('submit');
  await pause(100);
  verifier(postsVus.length === n0 && /Rien n’a été essayé/.test(parId['boite-resultat'].textContent), 'outlook.fr : aucun essai ni ajout envoyé');
  saisir('boite-adresse', 'banc..essai@hotmail.co.uk');
  verifier(!parId['boite-microsoft'].hidden, 'hotmail.co.uk : explication');
  saisir('boite-adresse', 'essai@exemple.invalid');
  verifier(parId['boite-microsoft'].hidden, 'adresse corrigée : explication retirée');
  // F2 : serveur saisi à la main jamais écrasé ; nom de connexion saisi à la main jamais réécrit
  vider(); saisir('boite-hote', 'imap.exemple.invalid'); saisir('boite-adresse', GM);
  verifier(sel.value === 'imap_generique' && v('boite-hote') === 'imap.exemple.invalid', 'serveur saisi à la main : ni fournisseur changé ni serveur écrasé');
  vider(); saisir('boite-adresse', 'essai@exemple.invalid'); saisir('boite-identifiant', 'nom-a-la-main');
  saisir('boite-adresse', 'autre@exemple.invalid');
  verifier(v('boite-identifiant') === 'nom-a-la-main', 'nom de connexion saisi à la main : jamais réécrit');
  // Gmail saisi à la main avec « Autre » : refus = même conseil
  vider(); saisir('boite-hote', 'imap.gmail.com'); saisir('boite-adresse', 'essai@exemple.invalid'); parId['boite-mdp'].value = 'mdp-fictif-du-banc';
  parId['boite-tester'].declencher('click');
  await attendre(() => parId['boite-resultat'].textContent.startsWith('Connexion refusée'), 'essai Autre + imap.gmail.com');
  verifier(/mot de passe d’application/.test(parId['boite-resultat'].textContent), 'Autre + imap.gmail.com : mot de passe d’application conseillé');
  fauxTester = null;
  // Relever : une relève par clic, jamais sans clic
  fauxReleve = {boites: 1, nouveaux: 0, erreurs: []};
  boiteAjoutee = {id: 'b-banc-rel', nom_affiche: 'Boîte du banc', adresse: 'banc@exemple.invalid', connecteur: 'imap_smtp', etat: 'pret',
    active: true, mot_de_passe: 'present', reglage: {prereglage: 'imap_generique', hote: 'imap.exemple.invalid', port: 993, tls: 'implicite', identifiant: 'banc@exemple.invalid'}};
  await ctx.rafraichirBoites();
  const releves = () => posts('/api/releve').map(x => x[1]);
  let r0 = releves().length;
  trouver(parId['gestion-boites'], 'BUTTON', 'Relever').declencher('click');
  await attendre(() => releves().length === r0 + 1 && parId.info.textContent.startsWith('Relève terminée'), '(a) Relever une boîte');
  verifier(JSON.parse(releves()[r0]).boite === 'b-banc-rel' && parId.info.textContent.includes('Boîte du banc : relevée'), '(a) une relève de CETTE boîte, résultat par boîte');
  r0 = releves().length;
  parId['gerer-relever-tout'].declencher('click');
  await attendre(() => releves().length === r0 + 1, '(a) Relever toutes les boîtes');
  await pause(100);
  verifier(releves().length === r0 + 1 && releves()[r0] === '{}', '(a) « Relever toutes les boîtes » : une relève, toutes les boîtes');
  // (b) après « Boîte ajoutée » : un bouton, aucune relève automatique
  fauxCreation = {id: 'b-banc-rel', nom_affiche: 'Boîte du banc'};
  vider(); saisir('boite-adresse', 'banc@exemple.invalid'); saisir('boite-hote', 'imap.exemple.invalid'); parId['boite-mdp'].value = 'mdp-fictif-du-banc';
  r0 = releves().length;
  parId['form-boite'].declencher('submit');
  await attendre(() => !parId['boite-apres-ajout'].hidden, '(b) « Relever maintenant » proposé');
  await pause(100);
  verifier(releves().length === r0, '(b) aucune relève sans clic');
  parId['boite-relever-maintenant'].declencher('click');
  await attendre(() => releves().length === r0 + 1, '(b) Relever maintenant');
  verifier(JSON.parse(releves()[r0]).boite === 'b-banc-rel' && parId['boite-apres-ajout'].hidden, '(b) une relève de la boîte ajoutée');
  fauxCreation = null;
  // (c) état vide de la liste : un vrai bouton « Relever »
  ctx.rendreListe([], '');
  r0 = releves().length;
  const bv = trouver(parId['liste-messages'], 'BUTTON', 'Relever');
  verifier(Boolean(bv), '(c) état vide : bouton « Relever » avec son libellé');
  bv.declencher('click');
  await attendre(() => releves().length === r0 + 1, '(c) Relever depuis l’état vide');
  await pause(100);
  verifier(releves().length === r0 + 1, '(c) une relève par clic');
  fauxReleve = null; boiteAjoutee = null;
  verifier(envois.fautes.length === 0, 'en-têtes conformes');
  console.log(bilan.join('\n'));
  console.log('PARCOURS FORMULAIRE COMPLET : ' + bilan.length + ' contrôles');
  process.exit(0);
}

// Mode « etat » : la page ne ment pas et ne perd pas l'état. Chaque contrôle est noté ; les échecs sont tous listés.
async function parcoursEtat() {
  const rouges = [];
  const voir = (cond, quoi) => { if (cond) bilan.push(quoi); else rouges.push(quoi); };
  const essai = async (quoi, f) => { try { await f(); } catch (e) { rouges.push(quoi + ' : ' + e.message); } };
  const reel = (u, i, entetes) => fetch(BASE + u, Object.assign({}, i, {headers: entetes}));
  const coupure = () => Promise.reject(new TypeError('coupure du banc'));
  const ids = () => lignes().map(li => li.dataset.id);
  const accord2 = n => n + (n < 2 ? ' message' : ' messages');

  await essai('liste : la plus récente demande gagne', async () => {
    let liberer = null;
    crochet = (u, i, h) => /^\/api\/messages\?/.test(u) && !liberer ? new Promise(r => { liberer = () => r(reel(u, i, h)); }) : null;
    const ancienne = ctx.chargerMessages();
    await attendre(() => liberer, 'liste retenue');
    parId.recherche.value = 'facture';
    await ctx.chargerMessages();
    const compte = parId['boite-compte'].textContent;
    liberer(); await ancienne.catch(() => {});
    crochet = null;
    voir(parId['boite-compte'].textContent === compte && compte === accord2(lignes().length), 'liste : réponse ancienne ignorée (« ' + parId['boite-compte'].textContent + ' », attendu « ' + compte + ' », ' + lignes().length + ' lignes)');
    parId.recherche.value = '';
    await ctx.chargerMessages();
  });
  await essai('lecture : la plus récente ouverture gagne', async () => {
    const [a, b] = ids();
    let liberer = null;
    crochet = (u, i, h) => u === '/api/messages/' + a && !liberer ? new Promise(r => { liberer = () => r(reel(u, i, h)); }) : null;
    const ancienne = ctx.ouvrirMessage(a, false);
    await attendre(() => liberer, 'ouverture retenue');
    await ctx.ouvrirMessage(b, false);
    liberer(); await ancienne.catch(() => {});
    crochet = null;
    const titre = lignes().find(li => li.dataset.id === b).tous().find(e => e.classList && e.classList.contains('ligne-corps')).title;
    voir(titre.endsWith(parId['lecteur-objet'].textContent), 'lecture : le dernier message demandé reste affiché');
  });
  await essai('rafraîchissement : une coupure n’est pas avalée', async () => {
    const [a] = ids();
    await ctx.ouvrirMessage(a, false);
    crochet = u => u === '/api/messages/' + a ? coupure() : null;
    let leve = null;
    await ctx.rafraichirBoite().catch(e => { leve = e; });
    crochet = null;
    voir(leve && leve.code === 'reseau' && !parId['lecteur-message'].hidden, 'rafraîchissement : erreur réseau transmise, lecture gardée');
    leve = null;
    crochet = u => u === '/api/messages/banc:INBOX:999' ? coupure() : null;
    leve = await ctx.messagePour('banc:INBOX:999').then(() => null, e => e);
    crochet = null;
    voir(leve && leve.code === 'reseau', 'messagePour : erreur réseau transmise, pas « Message introuvable »');
  });
  await essai('retour à la liste : focus sur la ligne', async () => {
    const [a] = ids();
    await ctx.ouvrirMessage(a, true);
    ctx.revenirListe();
    voir(globalThis.dernierFocus && globalThis.dernierFocus.classList.contains('ligne-corps'), 'retour à la liste : focus sur le bouton d’ouverture');
  });
  await essai('navigation : focus rendu au bouton replié', async () => {
    const replier = parId['nav-boites'].tous().find(e => e.tagName === 'BUTTON' && e.classList.contains('replier'));
    replier.declencher('click');
    await pause(50);
    const f = globalThis.dernierFocus;
    voir(f && f.classList.contains('replier') && parId['nav-boites'].tous().includes(f) && f.getAttribute('aria-expanded') === 'false', 'navigation : focus sur le bouton recréé');
    f && f.declencher && f.declencher('click');
    await pause(50);
  });
  await essai('bilan d’une application', async () => {
    const t = ctx.bilanApplication({appliquees: 1, conflits: [{}], echecs: [{motif: 'erreur_connecteur'}]});
    voir(/1 message modifié/.test(t) && /1 laissé tel quel/.test(t) && /1 refusé/.test(t), 'proposition de l’assistant : succès, conflits et échecs (« ' + t + ' »)');
  });
  await essai('phrase courte après « Confirmer »', async () => {
    const [a] = ids();
    await ctx.preparerGroupe('suggerer_suppression', [a]);
    await ctx.confirmerApercu();
    voir(parId.info.textContent === '1 message rangé dans « Suggestions de suppression ».', 'résultat court : « ' + parId.info.textContent + ' »');
  });
  await essai('réglage de relève : rétabli si refus', async () => {
    await aller('reglages');
    const avant = parId['reglage-releve'].value;
    crochet = (u, i) => u === '/api/reglages' && i.method === 'POST' ? coupure() : null;
    parId['reglage-releve'].value = '5';
    parId['reglage-releve'].declencher('change');
    await attendre(() => parId.erreur.textContent !== '', 'refus du réglage');
    crochet = null;
    voir(parId['reglage-releve'].value === avant, 'réglage de relève : valeur enregistrée rétablie (« ' + parId['reglage-releve'].value + ' »)');
    parId.erreur.textContent = '';
  });
  await essai('tri : une coupure garde l’aperçu, un succès recharge la liste', async () => {
    await aller('tris');
    await attendre(() => parId['choix-regles'].tous().filter(e => e.tagName === 'INPUT').length > 0, 'règles à cocher');
    const c = parId['choix-regles'].tous().find(e => e.tagName === 'INPUT'); c.checked = true;
    parId.simuler.declencher('click');
    await attendre(() => !parId['panneau-plan'].hidden && !parId.appliquer.disabled, 'aperçu du tri');
    crochet = u => /\/appliquer$/.test(u) ? coupure() : null;
    parId.appliquer.declencher('click');
    await attendre(() => parId.erreur.textContent !== '', 'coupure pendant « Appliquer »');
    crochet = null;
    voir(!parId['panneau-plan'].hidden && parId['plan-contenu'].tous().some(e => e.tagName === 'INPUT'), 'tri : aperçu gardé après une coupure');
    const avant = requetesMessages;
    parId.erreur.textContent = '';
    parId.appliquer.declencher('click');
    await attendre(() => parId.info.textContent.startsWith('Tri appliqué'), 'tri appliqué');
    await pause(100);
    voir(requetesMessages > avant, 'tri : liste rechargée après le tri');
  });
  await essai('envoi coupé puis « envoi à vérifier »', async () => {
    const fv = {id: 'b-banc-coupe', boite: 'pro', de: 'moi@pro.example', en_reponse_a: null, destinataires: ['a@un.example'],
      objet: 'Envoi coupé du banc', texte: 'Bonjour', auteur: 'utilisateur', statut: 'brouillon', cree_le: '2026-12-08T09:00:00Z',
      destinataires_attendus: null, destinataire_change: false};
    let coupe = false, enregistrement = null;
    crochet = (u, i) => {
      if (i.method !== 'POST' && u.startsWith('/api/brouillons')) return json200({brouillons: [Object.assign({}, fv, {a_verifier: coupe})], envoi: 'active'});
      if (u === '/api/brouillons/' + fv.id + '/modifier') return enregistrement ? new Promise(r => { enregistrement.liberer = () => r(json200({brouillon: fv})); }) : json200({brouillon: fv});
      if (u === '/api/envois/apercu') return json200({brouillon: fv.id, jeton: 'jeton-banc', empreinte: 'e'.repeat(64), de: fv.de,
        destinataires: fv.destinataires, objet: fv.objet, texte: fv.texte, taille: 120, destinataire_change: false, destinataires_attendus: null});
      if (u === '/api/envois/' + fv.id + '/executer') { coupe = true; return coupure(); }
      return null;
    };
    await aller('brouillons');
    await attendre(() => parId['liste-brouillons'].textContent.includes('Envoi coupé du banc'), 'brouillon listé');
    parId['liste-brouillons'].tous().find(e => e.tagName === 'BUTTON' && e.textContent === 'Ouvrir').declencher('click');
    await attendre(() => !parId['form-brouillon'].hidden, 'brouillon ouvert');
    enregistrement = {};
    parId['form-brouillon'].declencher('submit');
    await attendre(() => enregistrement.liberer, 'enregistrement retenu');
    voir(parId['brouillon-enregistrer'].disabled, 'brouillon : « Enregistrer » grisé pendant la requête');
    enregistrement.liberer();
    await attendre(() => /Brouillon enregistré/.test(parId.info.textContent), 'brouillon enregistré');
    enregistrement = null;
    voir(!parId['brouillon-enregistrer'].disabled, 'brouillon : « Enregistrer » rendu après la requête');
    parId['brouillon-envoyer'].declencher('click');
    await attendre(() => parId['dialogue-envoi'].open, 'aperçu de l’envoi');
    parId['envoi-retape'].value = 'a@un.example'; parId['envoi-retape'].declencher('input');
    parId['confirmer-envoi'].declencher('click');
    await attendre(() => !parId['envoi-resultat'].hidden && coupe, 'envoi coupé');
    voir(/peut-être parti/.test(parId['envoi-resultat'].textContent), 'envoi coupé : « ' + parId['envoi-resultat'].textContent + ' »');
    parId['fermer-envoi'].declencher('click');
    await attendre(() => parId['liste-brouillons'].textContent.includes('Envoi à vérifier'), 'liste : envoi à vérifier');
    parId['liste-brouillons'].tous().find(e => e.tagName === 'BUTTON' && e.textContent === 'Ouvrir').declencher('click');
    await attendre(() => !parId['form-brouillon'].hidden, 'brouillon à vérifier ouvert');
    voir(!parId['brouillon-verifier'].hidden
      && parId['brouillon-envoyer'].disabled && parId['brouillon-abandonner'].disabled && parId['brouillon-enregistrer'].disabled,
      'envoi à vérifier : phrase affichée, envoi, abandon et enregistrement grisés (' + ['brouillon-verifier', 'brouillon-envoyer', 'brouillon-abandonner', 'brouillon-enregistrer'].map(k => k + '=' + (k === 'brouillon-verifier' ? parId[k].hidden : parId[k].disabled)).join(' ') + ')');
    voir(!parId['brouillon-parti'].hidden && !parId['brouillon-pas-parti'].hidden, 'envoi à vérifier : « Il est parti » et « Il n’est pas parti »');
    const demandes = [], envoyes = [];
    ctx.window.confirm = texte => { demandes.push(texte); return false; };
    crochet = u => { if (/\/(pas-)?parti$/.test(u)) envoyes.push(u); return null; };
    parId['brouillon-pas-parti'].declencher('click');
    parId['brouillon-parti'].declencher('click');
    await pause(150);
    voir(demandes.join(' | ') === 'Le message pourra être renvoyé. | Il sera rangé comme envoyé.' && envoyes.length === 0
      && !parId['form-brouillon'].hidden, 'parti / pas parti : une phrase à confirmer, rien envoyé sur « Annuler » (' + demandes.join(' | ') + ', ' + envoyes.length + ')');
    ctx.window.confirm = texte => { demandes.push(texte); return true; };
    parId['brouillon-parti'].declencher('click');
    await attendre(() => envoyes.length > 0, 'il est parti : confirmé');
    voir(envoyes.length === 1 && /\/parti$/.test(envoyes[0]), 'il est parti : une requête après la confirmation (' + envoyes.join(' ') + ')');
    delete ctx.window.confirm;
    crochet = null;
  });
  voir(ctx.texteARapprocher({a_rapprocher: [{motif: 'a_rapprocher'}]}) === ' Relevez cette boîte : le résultat de cette action n’est pas connu.',
    'résultat inconnu : la page demande de relever la boîte');
  voir(ctx.texteARapprocher({a_rapprocher: []}) === '' && ctx.texteARapprocher({}) === '', 'résultat inconnu : rien à dire sans lui');
  console.log(bilan.join('\n'));
  if (rouges.length) { console.log('ROUGES (' + rouges.length + ') :\n' + rouges.join('\n')); process.exit(1); }
  console.log('PARCOURS ETAT COMPLET : ' + bilan.length + ' contrôles');
  process.exit(0);
}

// Libellés dans la page, contre le VRAI serveur de démonstration (la boîte
// pro fictive annonce les libellés, la perso non) ; aucune réponse fictive du banc.
async function parcoursLibelles() {
  await aller('boites');
  const zone = parId['liste-libelles'];
  const cases = () => zone.tous().filter(e => e.tagName === 'INPUT');
  const ligne = nom => zone.enfants.find(li => li.textContent.includes(nom));
  const caseDe = nom => ligne(nom).tous().find(e => e.tagName === 'INPUT');
  await attendre(() => cases().length === 2, 'un interrupteur par boîte');
  verifier(cases().every(c => c.type === 'checkbox' && !c.checked), 'interrupteurs éteints par défaut');
  verifier(cases().every(c => c.parent.textContent.includes('Reporter mes étiquettes dans ma boîte')), 'libellé de l’interrupteur');
  verifier(!trouver(zone, 'BUTTON', 'Reporter maintenant'), 'éteint : pas de « Reporter maintenant »');
  const panneau = html.slice(html.indexOf('id="panneau-libelles"'), html.indexOf('id="liste-libelles"'));
  verifier(!/<p\b/.test(panneau) && !panneau.includes('En savoir plus'), 'panneau : titre seul, sans paragraphe d’explication');
  verifier(zone.enfants.length === 2 && !zone.tous().some(e => e.textContent === 'Expérimental'), 'aucune pastille « Expérimental »');
  const posts = u => postsVus.filter(x => x[0] === u);
  // refus dit en clair : la boîte perso n'annonce pas les libellés
  let c = caseDe('Boîte perso (fictive)'); c.checked = true; c.declencher('change');
  await attendre(() => ligne('Boîte perso (fictive)').textContent.includes('Ce serveur ne gère pas les libellés : vos étiquettes restent dans Luz Mail.'), 'refus dit en clair');
  verifier(!caseDe('Boîte perso (fictive)').checked, 'refus : interrupteur revenu éteint');
  verifier(JSON.parse(posts('/api/boites/perso/libelles')[0][1]).actif === true, 'refus : demande envoyée {actif: true}');
  // allumer la boîte pro
  c = caseDe('Boîte pro (fictive)'); c.checked = true; c.declencher('change');
  await attendre(() => Boolean(trouver(ligne('Boîte pro (fictive)'), 'BUTTON', 'Reporter maintenant les étiquettes déjà posées')), 'allumé : « Reporter maintenant »');
  verifier(caseDe('Boîte pro (fictive)').checked, 'allumé : interrupteur allumé');
  // relève en cours : refus traduit, aucun aperçu
  crochet = u => u === '/api/boites/pro/libelles/reporter' ? json200({erreur: 'releve_en_cours', detail: 'x'}, 409) : null;
  parId.erreur.textContent = '';
  trouver(ligne('Boîte pro (fictive)'), 'BUTTON', 'Reporter maintenant').declencher('click');
  await attendre(() => parId.erreur.textContent === 'Une relève est en cours : attendez sa fin ou arrêtez-la.', 'relève en cours : « ' + parId.erreur.textContent + ' »');
  verifier(parId['confirmation-libelles'].hidden, 'relève en cours : aucune confirmation');
  crochet = null; parId.erreur.textContent = '';
  const lu = await ctx.api('boites');
  verifier(lu.boites.find(b => b.id === 'pro').libelles === true && lu.boites.find(b => b.id === 'perso').libelles === false, 'GET /api/boites : champ libelles');
  // rien à reporter : dit, aucune passe
  trouver(ligne('Boîte pro (fictive)'), 'BUTTON', 'Reporter maintenant').declencher('click');
  await attendre(() => /Aucun message de cette boîte ne porte d’étiquette/.test(parId.info.textContent), 'rien à reporter : dit');
  verifier(parId['confirmation-libelles'].hidden, 'rien à reporter : aucune confirmation');
  // deux messages de la boîte pro étiquetés par l'utilisateur (aperçu + jeton, comme la page)
  const ms = (await ctx.api('messages', {requete: 'boite=pro'})).messages.slice(0, 2).map(m => m.id);
  verifier(ms.length === 2, 'deux messages de la boîte pro');
  const g = await ctx.api('groupe', {corps: {messages: ms, action: 'etiqueter', etiquette: 'Projets'}});
  await ctx.api('appliquer', {id: g.passe, corps: {jeton: g.jeton, empreinte: g.empreinte, decochees: []}});
  // aperçu, puis Renoncer : rien ne part
  const nApp = postsVus.filter(x => /\/api\/tri\/[^/]+\/appliquer$/.test(x[0])).length;
  const nAppLib = postsVus.filter(x => /\/appliquer$/.test(x[0])).length;
  trouver(ligne('Boîte pro (fictive)'), 'BUTTON', 'Reporter maintenant').declencher('click');
  await attendre(() => !parId['confirmation-libelles'].hidden, 'aperçu affiché');
  verifier(parId['confirmation-libelles'].parent === ligne('Boîte pro (fictive)') && globalThis.dernierFocus === parId['confirmer-libelles'],
    'aperçu : sous le bouton cliqué, focus sur « Confirmer »');
  verifier(/2 messages recevront un libellé/.test(parId['confirmation-libelles-texte'].textContent) && postsVus.filter(x => /\/appliquer$/.test(x[0])).length === nAppLib,
    'aperçu : « 2 messages recevront un libellé », rien avant Confirmer');
  parId['renoncer-libelles'].declencher('click');
  await pause(100);
  verifier(parId['confirmation-libelles'].hidden && postsVus.filter(x => /\/api\/tri\/[^/]+\/appliquer$/.test(x[0])).length === nApp, 'Renoncer : rien envoyé');
  // aperçu laissé sans réponse : il se ferme seul
  ctx.window.LUZ_CONFIRMATION_MS = 100;
  trouver(ligne('Boîte pro (fictive)'), 'BUTTON', 'Reporter maintenant').declencher('click');
  await attendre(() => !parId['confirmation-libelles'].hidden, 'aperçu avant expiration');
  delete ctx.window.LUZ_CONFIRMATION_MS;
  await attendre(() => parId['confirmation-libelles'].hidden && parId.info.textContent === 'Confirmation expirée : recommencez.', 'expiration : « ' + parId.info.textContent + ' »');
  verifier(ligne('Boîte pro (fictive)').textContent.includes('Confirmation expirée : recommencez.') &&
    postsVus.filter(x => /\/api\/tri\/[^/]+\/appliquer$/.test(x[0])).length === nApp, 'expiration : dit sous le bouton, rien envoyé');
  // aperçu, puis Confirmer
  trouver(ligne('Boîte pro (fictive)'), 'BUTTON', 'Reporter maintenant').declencher('click');
  await attendre(() => !parId['confirmation-libelles'].hidden, 'aperçu de nouveau');
  const commencerVrai = ctx.commencerAttente, attentesVues = [];
  ctx.commencerAttente = nom => { const fin = commencerVrai(nom); attentesVues.push(nom, parId.attente.textContent); return fin; };
  parId['confirmer-libelles'].declencher('click');
  await attendre(() => parId.info.textContent === 'Boîte pro (fictive) : 2 libellés reportés. Tout est reporté.', 'Confirmer : « ' + parId.info.textContent + ' »');
  ctx.commencerAttente = commencerVrai;
  verifier(attentesVues[0] === 'libelles' && attentesVues[1] === 'Report des libellés en cours…', 'bandeau pendant le report : « ' + attentesVues[1] + ' »');
  for (const [cle, texte] of [['releve', 'Relève en cours…'], ['appliquer', 'Tri en cours…'], ['annuler', 'Annulation en cours…'], ['libelles', 'Report des libellés en cours…']]) {
    const fin = commencerVrai(cle);
    verifier(!parId.attente.hidden && parId.attente.textContent === texte, 'bandeau : « ' + texte + ' »');
    fin();
  }
  verifier(Boolean(trouver(ligne('Boîte pro (fictive)'), 'BUTTON', 'Reporter maintenant')), 'tout reporté : « Reporter maintenant » revient');
  verifier(!parId['info-annuler'].hidden && parId['confirmation-libelles'].hidden, 'annulable juste après, confirmation refermée');
  // Reste à reporter : réponses du banc (54 étiquettes au-delà des 30 d'un report)
  const apiVrai = ctx.api;
  ctx.api = async (nom, o) => nom === 'boiteLibellesReporter' ? {passe: 'banc-reste', jeton: 'j', empreinte: 'e', restants: 54, phrase: '30 messages recevront un libellé.'}
    : nom === 'appliquer' && o && o.id === 'banc-reste' ? {appliquees: 29, conflits: [], echecs: [{rang: 3, motif: 'libelle_refuse'}], a_rapprocher: [], libelles_refuses: 1} : apiVrai(nom, o);
  trouver(ligne('Boîte pro (fictive)'), 'BUTTON', 'Reporter maintenant').declencher('click');
  await attendre(() => !parId['confirmation-libelles'].hidden, 'reste : aperçu');
  parId['confirmer-libelles'].declencher('click');
  await attendre(() => parId.info.textContent === 'Boîte pro (fictive) : 29 libellés reportés, 1 libellé refusé par votre messagerie, 54 restent.', 'reste et refus : « ' + parId.info.textContent + ' »');
  verifier(ctx.bilanApplication({appliquees: 1, conflits: [], echecs: [{motif: 'libelle_refuse'}, {motif: 'action_refusee'}], libelles_refuses: 1}) ===
    '1 message modifié, 1 refusé par le serveur (Le serveur ou le réglage de cette boîte ne permet pas cette action.), 1 libellé refusé par votre messagerie', 'libellé refusé compté à part');
  verifier(Boolean(trouver(ligne('Boîte pro (fictive)'), 'BUTTON', 'Reporter les suivants')), 'reste : « Reporter les suivants »');
  ctx.api = apiVrai;
  // Noms lisibles de la colonne des dossiers : deux corbeilles, un dossier vide replié, nom d'origine en info-bulle
  const fauxDossiers = [{nom: 'INBOX', role: 'reception', messages: 3, non_lus: 1}, {nom: '[Gmail]/Corbeille', role: 'corbeille', messages: 2, non_lus: 0},
    {nom: 'Trash', role: 'corbeille', messages: 1, non_lus: 0}, {nom: '[Gmail]/Messages envoyés', role: 'envoyes', messages: 4, non_lus: 0},
    {nom: '[Gmail]/Tous les messages', role: 'archive', messages: 9, non_lus: 0}, {nom: '[Gmail]/Important', role: 'autre', messages: 2, non_lus: 0},
    {nom: 'Notes', role: 'autre', messages: 0, non_lus: 0}, {nom: '[Gmail]/Brouillons', role: 'brouillons', messages: 0, non_lus: 0},
    {nom: 'Achats', role: 'autre', messages: 0, non_lus: 0, masque: true}, {nom: 'Sécurité', role: 'autre', messages: 2, non_lus: 1, masque: true}];
  ctx.api = async (nom, o) => nom === 'boites' ? {boites: [{id: 'g', nom_affiche: 'Gmail (fictive)', adresse: 'g@domaine.example', non_lus: 1, active: true, dossiers: fauxDossiers}]} : apiVrai(nom, o);
  await ctx.chargerReferences();
  const entrees = parId['nav-boites'].tous().filter(e => e.tagName === 'BUTTON' && e.classList.contains('dossier') && !e.classList.contains('autres-dossiers'));
  const nomDe = e => e.tous().find(x => x.classList.contains('nav-nom')).textContent;
  const visibles = entrees.filter(e => !e.parent.parent.hidden).map(nomDe);
  verifier(visibles.join('|') === 'Réception|Corbeille|Trash|Envoyés|Tous les messages|Important', 'dossiers visibles : ' + visibles.join(', '));
  const autres = parId['nav-boites'].tous().find(e => e.tagName === 'BUTTON' && e.classList.contains('autres-dossiers'));
  const replies = entrees.filter(e => e.parent.parent.hidden).map(nomDe);
  verifier(autres && autres.textContent === 'Autres dossiers (2)' && autres.getAttribute('aria-expanded') === 'false' && replies.join('|') === 'Notes|Brouillons',
    'dossiers vides repliés : ' + replies.join(', '));
  verifier(!entrees.some(e => ['Achats', 'Sécurité'].includes(nomDe(e))), 'dossier né d’un libellé reporté : pas montré');
  verifier(entrees.find(e => nomDe(e) === 'Envoyés').title === '[Gmail]/Messages envoyés' && entrees.find(e => nomDe(e) === 'Réception').title === 'INBOX', 'nom d’origine en info-bulle');
  verifier(ctx.libelleAction('deplacer', {dossier: '[Gmail]/Messages envoyés'}) === 'Déplacer vers « Envoyés »', 'aperçu : même nom que la colonne');
  autres.declencher('click');
  verifier(parId['nav-boites'].tous().find(e => e.classList && e.classList.contains('autres-dossiers')).getAttribute('aria-expanded') === 'true', '« Autres dossiers » se déplie');
  ctx.api = apiVrai;
  await ctx.chargerReferences();
  // éteindre : aucun « Reporter maintenant »
  c = caseDe('Boîte pro (fictive)'); c.checked = false; c.declencher('change');
  await attendre(() => !trouver(ligne('Boîte pro (fictive)'), 'BUTTON', 'Reporter maintenant'), 'éteint de nouveau');
  verifier(envois.fautes.length === 0, 'en-têtes conformes');
  const tout = Object.values(parId).map(e => e.textContent).join('\n');
  for (const mot of ['undefined', 'NaN', '[object', 'jeton', '/api/']) verifier(!tout.includes(mot), 'libellés : aucun « ' + mot + ' »');
  console.log(bilan.join('\n'));
  console.log('PARCOURS LIBELLES COMPLET : ' + bilan.length + ' contrôles');
  process.exit(0);
}
