-- SPDX-License-Identifier: MIT
-- Luz Mail - schema SQLite, version_contrat = 1 (non gele).
-- Une base par utilisateur, dans son dossier de donnees ; jamais de secret ici
-- (mots de passe et jetons = trousseau du systeme ; la base garde une reference).
-- Charge tel quel par socle/stockage.py (via mail/services.py)
-- (aucun RETURNING, aucune table STRICT) : essaye sous SQLite 3.50.4 et 3.51.0.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS meta (
  cle    TEXT NOT NULL PRIMARY KEY,
  valeur TEXT NOT NULL
);
INSERT OR IGNORE INTO meta (cle, valeur) VALUES ('version_contrat', '1');
INSERT OR IGNORE INTO meta (cle, valeur) VALUES ('application', 'luz-mail');

CREATE TABLE IF NOT EXISTS reglage (
  cle    TEXT NOT NULL PRIMARY KEY,
  valeur TEXT NOT NULL
);

-- Une boite. ref_secret = nom de l'entree du trousseau, JAMAIS la valeur.
CREATE TABLE IF NOT EXISTS boite (
  id            TEXT NOT NULL PRIMARY KEY,
  nom_affiche   TEXT NOT NULL,
  adresse       TEXT NOT NULL,
  connecteur    TEXT NOT NULL CHECK (connecteur IN ('factice','imap_smtp','gmail_oauth','microsoft_oauth')),
  hote_imap     TEXT,
  port_imap     INTEGER CHECK (port_imap IS NULL OR port_imap BETWEEN 1 AND 65535),
  hote_smtp     TEXT,
  port_smtp     INTEGER CHECK (port_smtp IS NULL OR port_smtp BETWEEN 1 AND 65535),
  chiffrement   TEXT NOT NULL DEFAULT 'tls' CHECK (chiffrement IN ('tls','starttls','bridge_local','aucun_factice')),
  ref_secret    TEXT,
  active        INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  etat          TEXT NOT NULL DEFAULT 'pret' CHECK (etat IN ('pret','releve','erreur','desactivee')),
  motif         TEXT,
  derniere_releve TEXT,
  cree_le       TEXT NOT NULL
);

-- Réglage d'une boîte IMAP ajoutée depuis la page. JAMAIS de mot de passe ici : il est au coffre
-- (socle/coffre.py), sous le nom rangé dans boite.ref_secret (`boite:<id>`). Table neuve : une base existante la reçoit.
-- Base existante : SQLite ne modifie pas un CHECK => la table est RECRÉÉE au lancement quand son CHECK ignore un
-- préréglage du schéma (services.migrer_prereglage : une transaction, colonnes nommées, idempotente).
-- 12 préréglages de fournisseurs ajoutés (même recréation : le CHECK de la base est comparé en ENSEMBLE).
CREATE TABLE IF NOT EXISTS boite_imap (
  boite_id     TEXT NOT NULL PRIMARY KEY REFERENCES boite(id) ON DELETE CASCADE,
  prereglage   TEXT NOT NULL CHECK (prereglage IN ('imap_generique','fastmail','free','gandi','gmail','gmx','icloud','infomaniak','laposte','orange','ovh_mx_plan','yahoo','zoho','proton_bridge')),
  hote         TEXT NOT NULL,
  port         INTEGER NOT NULL CHECK (port BETWEEN 1 AND 65535),
  identifiant  TEXT NOT NULL,
  tls          TEXT NOT NULL CHECK (tls IN ('implicite','starttls')),
  fichier_ca   TEXT,
  delai_s      REAL NOT NULL DEFAULT 30 CHECK (delai_s > 0 AND delai_s <= 300),
  -- Base existante : colonnes ajoutées au lancement par `ALTER TABLE … ADD COLUMN` (services).
  dossier_corbeille     TEXT CHECK (dossier_corbeille IS NULL OR length(dossier_corbeille) BETWEEN 1 AND 200),
  connexion_reussie_le  TEXT
);

-- Le dossier « Suggestions de suppression » a-t-il été créé par Luz Mail ou adopté
-- (il existait avant, l'utilisateur a confirmé) ? Aucune ligne = jamais utilisé par ce code.
-- Libellé posé par Luz Mail chez le fournisseur ; nom en NFC sans la casse. dossier_avant = 1 : un dossier de ce
-- nom existait déjà dans la boîte avant la première pose (il reste montré).
CREATE TABLE IF NOT EXISTS libelle_reporte (
  boite_id      TEXT NOT NULL REFERENCES boite(id) ON DELETE CASCADE,
  nom           TEXT NOT NULL,
  dossier_avant INTEGER NOT NULL CHECK (dossier_avant IN (0, 1)),
  PRIMARY KEY (boite_id, nom)
);

CREATE TABLE IF NOT EXISTS dossier_suggestions (
  boite_id  TEXT NOT NULL PRIMARY KEY REFERENCES boite(id) ON DELETE CASCADE,
  origine   TEXT NOT NULL CHECK (origine IN ('cree','adopte')),
  le        TEXT NOT NULL,
  nom       TEXT
);

CREATE TABLE IF NOT EXISTS dossier (
  boite_id     TEXT NOT NULL REFERENCES boite(id) ON DELETE CASCADE,
  nom          TEXT NOT NULL,
  role         TEXT NOT NULL DEFAULT 'autre'
               CHECK (role IN ('reception','envoyes','brouillons','archive','corbeille','indesirables','autre')),
  uidvalidity  INTEGER,
  dernier_uid  INTEGER NOT NULL DEFAULT 0,
  nature       TEXT CHECK (nature IS NULL OR nature IN ('reel','tout','virtuel')),   -- NULL = base d'avant
  role_annonce INTEGER NOT NULL DEFAULT 0,   -- rôle lu d'un attribut du serveur (1) ou du nom (0)
  identite_verifiee INTEGER NOT NULL DEFAULT 0,   -- 0 = à relire depuis 0 (base d'avant le rapprochement par empreinte)
  PRIMARY KEY (boite_id, nom)
);

-- Un message releve. Texte reduit borne (64 Kio) ; pieces jointes listees, jamais ouvertes.
CREATE TABLE IF NOT EXISTS message (
  id                 TEXT NOT NULL PRIMARY KEY,
  boite_id           TEXT NOT NULL REFERENCES boite(id) ON DELETE CASCADE,
  dossier            TEXT NOT NULL,
  uid                INTEGER NOT NULL,
  message_id         TEXT,
  date_envoi         TEXT,
  date_releve        TEXT NOT NULL,
  expediteur         TEXT NOT NULL,
  expediteur_domaine TEXT NOT NULL,
  destinataires      TEXT NOT NULL DEFAULT '[]',       -- JSON : liste d'adresses
  objet              TEXT NOT NULL DEFAULT '',
  texte              TEXT NOT NULL DEFAULT '' CHECK (length(texte) <= 65536),
  liste_id           TEXT,
  list_unsubscribe   TEXT,
  pieces_jointes     TEXT NOT NULL DEFAULT '[]',       -- JSON : [{nom, type, taille}]
  lu                 INTEGER NOT NULL DEFAULT 0 CHECK (lu IN (0,1)),
  drapeau            INTEGER NOT NULL DEFAULT 0 CHECK (drapeau IN (0,1)),
  archive            INTEGER NOT NULL DEFAULT 0 CHECK (archive IN (0,1)),
  UNIQUE (boite_id, dossier, uid)
);
CREATE INDEX IF NOT EXISTS message_par_date ON message(date_envoi);

CREATE TABLE IF NOT EXISTS etiquette (
  id      TEXT NOT NULL PRIMARY KEY,
  nom     TEXT NOT NULL UNIQUE CHECK (length(nom) BETWEEN 1 AND 60)
);

CREATE TABLE IF NOT EXISTS message_etiquette (
  message_id   TEXT NOT NULL REFERENCES message(id) ON DELETE CASCADE,
  etiquette_id TEXT NOT NULL REFERENCES etiquette(id) ON DELETE CASCADE,
  auteur       TEXT NOT NULL CHECK (auteur IN ('utilisateur','regle')),
  pose_le      TEXT NOT NULL,
  PRIMARY KEY (message_id, etiquette_id)
);

-- Une regle au format contrats/regle-format.md. Une proposition de l'IA reste 'proposee'.
CREATE TABLE IF NOT EXISTS regle (
  id          TEXT NOT NULL PRIMARY KEY,
  nom         TEXT NOT NULL,
  definition  TEXT NOT NULL,                  -- JSON valide par mail/regles.py
  ordre       INTEGER NOT NULL DEFAULT 100,
  statut      TEXT NOT NULL DEFAULT 'active' CHECK (statut IN ('active','inactive','proposee')),
  auteur      TEXT NOT NULL CHECK (auteur IN ('utilisateur','ia')),
  cree_le     TEXT NOT NULL,
  modifie_le  TEXT NOT NULL,
  -- une regle n'est active que par un geste de l'utilisateur (une regle de l'IA aussi)
  activee_par TEXT CHECK (activee_par IS NULL OR activee_par = 'utilisateur'),
  -- COALESCE : sans lui, activee_par NULL rend le CHECK NULL, donc accepte
  CHECK (statut <> 'active' OR COALESCE(activee_par, '') = 'utilisateur')
);

-- Une passe de tri : simulee, puis appliquee sur clic, puis eventuellement annulee.
CREATE TABLE IF NOT EXISTS passe_tri (
  id          TEXT NOT NULL PRIMARY KEY,
  regles      TEXT NOT NULL,                  -- JSON : ids des regles utilisees
  empreinte   TEXT NOT NULL CHECK (length(empreinte) = 64),
  etat        TEXT NOT NULL CHECK (etat IN ('simulee','appliquee','annulee')),
  simulee_le  TEXT NOT NULL,
  appliquee_le TEXT,
  annulee_le  TEXT
);

CREATE TABLE IF NOT EXISTS operation (
  id          TEXT NOT NULL PRIMARY KEY,
  passe_id    TEXT NOT NULL REFERENCES passe_tri(id) ON DELETE CASCADE,
  rang        INTEGER NOT NULL,
  message_id  TEXT NOT NULL,
  regle_id    TEXT NOT NULL,
  action      TEXT NOT NULL CHECK (action IN ('etiqueter','retirer_etiquette','deplacer','archiver',
                                              'marquer_lu','marquer_non_lu','drapeau','retirer_drapeau',
                                              'preparer_brouillon')),
  parametres  TEXT NOT NULL DEFAULT '{}',
  etat_avant  TEXT NOT NULL,
  etat_apres  TEXT NOT NULL,
  statut      TEXT NOT NULL DEFAULT 'prevue' CHECK (statut IN ('prevue','decochee','appliquee','annulee','conflit','echec')),
  libelle     INTEGER NOT NULL DEFAULT 0,  -- 1 = cette opération a posé ou retiré le libellé du fournisseur (trace lue par l'annulation)
  brouillon_id TEXT,                       -- brouillon créé par cette opération : le seul que son annulation abandonne
  UNIQUE (passe_id, rang)
);

-- Message illisible à la relève : redemandé tant que essais < services.ESSAIS_ILLISIBLE, puis laissé et compté.
CREATE TABLE IF NOT EXISTS releve_echec (
  boite_id  TEXT NOT NULL,
  dossier   TEXT NOT NULL,
  uid       INTEGER NOT NULL,
  essais    INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (boite_id, dossier, uid)
);

CREATE TABLE IF NOT EXISTS brouillon (
  id           TEXT NOT NULL PRIMARY KEY,
  boite_id     TEXT NOT NULL REFERENCES boite(id) ON DELETE CASCADE,
  en_reponse_a TEXT,
  destinataires TEXT NOT NULL DEFAULT '[]',
  objet        TEXT NOT NULL DEFAULT '',
  texte        TEXT NOT NULL DEFAULT '',
  auteur       TEXT NOT NULL CHECK (auteur IN ('utilisateur','ia','regle')),
  statut       TEXT NOT NULL DEFAULT 'brouillon' CHECK (statut IN ('brouillon','envoye','abandonne')),
  cree_le      TEXT NOT NULL,
  -- un brouillon de l'IA ou d'une regle n'est jamais marque envoye sans passer par l'utilisateur
  envoye_par   TEXT CHECK (envoye_par IS NULL OR envoye_par = 'utilisateur'),
  -- 1 = envoi commence, resultat inconnu : ni renvoi ni modification avant le choix de l'utilisateur
  a_verifier   INTEGER NOT NULL DEFAULT 0 CHECK (a_verifier IN (0,1)),
  CHECK (statut <> 'envoye' OR COALESCE(envoye_par, '') = 'utilisateur')
);

-- Jeton d'action sur clic : seul son sha256 est stocke ; lie a l'empreinte de ce qui est montre.
CREATE TABLE IF NOT EXISTS jeton_action (
  sha256      TEXT NOT NULL PRIMARY KEY CHECK (length(sha256) = 64),
  nature      TEXT NOT NULL CHECK (nature IN ('appliquer_tri','annuler_tri','envoyer','corbeille')),
  empreinte   TEXT NOT NULL CHECK (length(empreinte) = 64),
  expire_le   TEXT NOT NULL,
  consomme_le TEXT
);

CREATE TABLE IF NOT EXISTS proposition_ia (
  id          TEXT NOT NULL PRIMARY KEY,
  nature      TEXT NOT NULL CHECK (nature IN ('classement','regle','resume','brouillon')),
  message_id  TEXT,
  contenu     TEXT NOT NULL,                  -- JSON, valide avant insertion
  statut      TEXT NOT NULL DEFAULT 'proposee' CHECK (statut IN ('proposee','acceptee','refusee')),
  cree_le     TEXT NOT NULL
);

-- Journal en ajout seul.
CREATE TABLE IF NOT EXISTS journal_action (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  horodatage TEXT NOT NULL,
  evenement  TEXT NOT NULL,
  auteur     TEXT NOT NULL CHECK (auteur IN ('utilisateur','application','ia','regle')),
  details    TEXT NOT NULL DEFAULT '{}'
);
CREATE TRIGGER IF NOT EXISTS journal_action_sans_modification
  BEFORE UPDATE ON journal_action BEGIN SELECT RAISE(ABORT, 'journal en ajout seul'); END;
CREATE TRIGGER IF NOT EXISTS journal_action_sans_suppression
  BEFORE DELETE ON journal_action BEGIN SELECT RAISE(ABORT, 'journal en ajout seul'); END;

-- Mise à la corbeille sur CLIC (route `/api/corbeille/executer`, jeton à usage unique). Trace d'origine
-- pour « Remettre en place » ; aucune règle ni l'assistant n'écrit ici. Créée par CREATE IF NOT EXISTS (base existante).
CREATE TABLE IF NOT EXISTS corbeille_trace (
  message_id  TEXT PRIMARY KEY NOT NULL,
  boite_id    TEXT NOT NULL,
  origine     TEXT NOT NULL CHECK (length(origine) BETWEEN 1 AND 500),
  cible       TEXT NOT NULL CHECK (length(cible) BETWEEN 1 AND 500),
  le          TEXT NOT NULL
);
