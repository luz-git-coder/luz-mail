# SPDX-License-Identifier: MIT
"""Refus et vérifications de sécurité : nom de dossier, hôte changé, adresse hostile, envoi refusé en partie, boîtes
confiées, vérification du certificat.
Un test par cas, chacun avec son contrôle positif. Aucun vrai serveur, aucun vrai compte, mots de passe FICTIFS."""
from __future__ import annotations

import io
import json
import shutil
import ssl
import tempfile
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path

from mail import regles
from mail.brouillons import _lien_envoi, empreinte_envoi
from mail.connecteur import ActionRefusee
from mail.connecteurs import envoi_smtp
from mail.connecteurs.imap_smtp import ImapSmtp, etat_autorites, reglage_depuis_prereglage
from mail.gestion_boites import MotDePasseAttendu
from mail.lancer import assembler, avertir_certificats
from mail.prise_ia import OutilsMail
from socle import stockage
from socle.http_local import ErreurHTTP
from socle.mcp import Refus
from tests.envoi.test_envoi import BaseEnvoi

HORLOGE = lambda: datetime(2026, 12, 7, 23, 30, tzinfo=timezone.utc)  # noqa: E731
HOSTILES = ('a@b.fr, c@d.fr', '<a@b.fr> <c@d.fr>', 'x@y.fr\r\nBcc: z@w.fr')


def regle_deplacer(dossier):
    return {'format': 1, 'nom': 'Essai N1', 'si': {'champ': 'objet', 'op': 'contient', 'valeur': 'e'},
            'alors': [{'action': 'deplacer', 'dossier': dossier}]}


class BaseDemo(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp(prefix='luz-2314-'))
        serveur, self.s = assembler(self.dossier / 'donnees', demo=True, horloge=HORLOGE)
        serveur.server_close()
        self.cx = self.s.cx

    def tearDown(self):
        self.s.fermer()
        shutil.rmtree(str(self.dossier), ignore_errors=True)

    def erreur(self, f):
        try:
            f()
        except ErreurHTTP as e:
            return e.statut, e.code
        self.fail('aucune erreur')

    def message(self, boite='pro'):
        return self.cx.execute('SELECT id FROM message WHERE boite_id = ? ORDER BY id LIMIT 1', (boite,)).fetchone()[0]

    def journal(self):
        return ' '.join(e for (e,) in self.cx.execute('SELECT evenement FROM journal_action').fetchall())


# ---- Jamais la corbeille ni les indésirables par une règle ou une proposition ----
class TestNomDeDossierValidateur(unittest.TestCase):
    def test_trois_cas_du_rapport_refuses(self):
        for nom in ('Trash', '[Gmail]/Corbeille', 'INBOX.Trash', '[Gmail]/Spam', 'Junk'):
            self.assertIn('dossier_interdit', [e['code'] for e in regles.valider(regle_deplacer(nom))], nom)
        self.assertEqual(regles.valider(regle_deplacer('Factures')), [])          # contrôle positif


class TestNomDeDossierService(BaseDemo):
    def setUp(self):
        super().setUp()
        # boîte dont la corbeille porte un nom INHABITUEL : seul son rôle (lu au serveur, rangé en base) la trahit
        self.cx.execute("INSERT OR REPLACE INTO dossier (boite_id, nom, role, uidvalidity) VALUES ('pro', 'Poubelle-perso', "
                        "'corbeille', 1)")

    def test_nom_inhabituel_refuse_a_la_creation_et_a_l_essai(self):
        self.assertFalse(regles.dossier_interdit('Poubelle-perso'))              # le nom seul ne suffit pas
        self.assertEqual(self.erreur(lambda: self.s.regle_creer({'definition': regle_deplacer('Poubelle-perso')})),
                         (422, 'regle_invalide'))
        self.assertFalse(self.s.regles_valider({'definition': regle_deplacer('Poubelle-perso')})['valide'])
        self.assertEqual(self.erreur(lambda: self.s.tri_simuler({'definitions': [regle_deplacer('Poubelle-perso')]})),
                         (422, 'regle_invalide'))
        self.assertTrue(self.s.regle_creer({'definition': regle_deplacer('Factures')}))   # contrôle positif

    def test_regle_ancienne_refusee_a_l_execution(self):
        mid = self.message()
        vue = self.s._vue(mid)
        self.assertEqual(self.s._statut_execution(vue, 'deplacer', {'dossier': 'Poubelle-perso'}, 'regle'), 'action_refusee')
        self.assertEqual(self.s._statut_execution(vue, 'deplacer', {'dossier': 'Trash'}, 'regle'), 'action_refusee')
        self.assertEqual(self.cx.execute('SELECT dossier FROM message WHERE id = ?', (mid,)).fetchone()[0], vue['dossier'])
        self.assertIsNone(self.s._statut_execution(vue, 'deplacer', {'dossier': 'Factures'}, 'regle'))   # contrôle

    def test_proposition_de_l_assistant_refusee(self):
        outils = OutilsMail(self.dossier / 'donnees', horloge=HORLOGE, instant=lambda: 0.0)
        with self.assertRaises(Refus):
            outils._proposer_regle(self.cx, ['pro'], {'definition': regle_deplacer('Poubelle-perso')})
        with self.assertRaises(Refus):
            outils._proposer_regle(self.cx, ['pro'], {'definition': regle_deplacer('INBOX.Trash')})
        self.assertEqual(outils._proposer_regle(self.cx, ['pro'], {'definition': regle_deplacer('Factures')})[0]['statut'],
                         'proposee')


class FauxConn:
    capabilities = ('IMAP4REV1', 'MOVE', 'UIDPLUS')

    def __init__(self):
        self.commandes, self.untagged_responses = [], {}

    def list(self):
        return 'OK', [b'(\\HasNoChildren) "/" "INBOX"', b'(\\HasNoChildren \\Trash) "/" "Poubelle"',
                      b'(\\HasNoChildren \\Junk) "/" "Pourris"', b'(\\HasNoChildren) "/" "Bac"',
                      b'(\\HasNoChildren) "/" "Factures"']

    def uid(self, *a):
        self.commandes.append(a[0])
        return 'OK', [b'']


class TestNomDeDossierConnecteur(unittest.TestCase):
    def connecteur(self, conn):
        c = ImapSmtp(reglage_depuis_prereglage('imap_generique', hote='127.0.0.1', port=1, identifiant='moi',
                                               dossier_corbeille='Bac', delai_s=5))
        c._session = lambda contexte, travail: travail(conn)
        c._ouvrir_dossier = lambda *a: None
        c._exiger_message = lambda *a: None
        return c

    def test_role_lu_au_serveur_refuse_avant_tout_move(self):
        for cible in ('Poubelle', 'Pourris', 'Bac'):        # \Trash, \Junk, dossier_corbeille du réglage
            conn = FauxConn()
            with self.assertRaises(ActionRefusee):
                self.connecteur(conn).appliquer({'action': 'deplacer', 'parametres': {'dossier': cible}, 'dossier': 'INBOX',
                                                 'uid': 5, 'uidvalidity': 7, 'message_id': '<m@exemple.invalid>'}, None)
            self.assertNotIn('MOVE', conn.commandes, cible)
        conn = FauxConn()                                   # contrôle positif : un dossier ordinaire part en MOVE
        self.connecteur(conn).appliquer({'action': 'deplacer', 'parametres': {'dossier': 'Factures'}, 'dossier': 'INBOX',
                                         'uid': 5, 'uidvalidity': 7, 'message_id': '<m@exemple.invalid>'}, None)
        self.assertIn('MOVE', conn.commandes)


# ---- Brouillons d'une règle ou de l'assistant validés, destinataires revérifiés à l'envoi ----
class TestAdresseHostile(BaseDemo):
    def proposition_brouillon(self, mid):
        pid = 'ia-' + mid[-8:] + str(self.cx.execute('SELECT count(*) FROM proposition_ia').fetchone()[0])
        self.cx.execute('INSERT INTO proposition_ia (id, nature, message_id, contenu, statut, cree_le) VALUES (?,?,?,?,?,?)',
                        (pid, 'brouillon', mid, json.dumps({'texte': 'Bonjour', 'motif': ''}), 'proposee',
                         HORLOGE().isoformat()))
        return pid

    def test_adresse_hostile_jamais_destinataire(self):
        mid = self.message()
        for hostile in HOSTILES:
            self.cx.execute('UPDATE message SET expediteur = ? WHERE id = ?', (hostile, mid))
            r = self.s.assistant_accepter({}, id=self.proposition_brouillon(mid))
            self.assertEqual(r['destinataires'], [], hostile)
            self.assertEqual(json.loads(self.cx.execute('SELECT destinataires FROM brouillon WHERE id = ?',
                                                        (r['brouillon'],)).fetchone()[0]), [])
            self.assertIsNone(self.s._statut_execution(self.s._vue(mid), 'preparer_brouillon', {'modele': 'Merci'}, 'regle'))
            d = self.cx.execute("SELECT destinataires FROM brouillon WHERE auteur = 'regle' ORDER BY rowid DESC").fetchone()[0]
            self.assertEqual(json.loads(d), [], hostile)
            self.cx.execute("UPDATE brouillon SET statut = 'abandonne' WHERE auteur = 'regle'")
        self.cx.execute('UPDATE message SET expediteur = ? WHERE id = ?', ('Nom <ok@exemple.invalid>', mid))   # contrôle
        self.assertEqual(self.s.assistant_accepter({}, id=self.proposition_brouillon(mid))['destinataires'],
                         ['ok@exemple.invalid'])

    def test_destinataires_revalides_a_l_apercu_et_a_l_envoi(self):
        self.s.reglages_modifier({'envoi': 'active'})
        bid = 'b-hostile0000001'
        self.cx.execute("INSERT INTO brouillon (id, boite_id, en_reponse_a, destinataires, objet, texte, auteur, statut, "
                        "cree_le) VALUES (?, 'pro', NULL, ?, 'Re: x', 'texte', 'ia', 'brouillon', ?)",
                        (bid, json.dumps([HOSTILES[0]]), HORLOGE().isoformat()))
        self.assertEqual(self.erreur(lambda: self.s.envoi_apercu({'brouillon': bid})), (422, 'brouillon_invalide'))
        b = self.s._brouillon(bid)
        e = empreinte_envoi(b)
        with stockage.transaction(self.cx):
            jeton, _x = self.s._emettre_jeton('envoyer', _lien_envoi(bid, e))
        self.assertEqual(self.erreur(lambda: self.s.envoi_executer({'jeton': jeton, 'empreinte': e,
                                                                     'adresse_retapee': HOSTILES[0]}, id=bid)),
                         (422, 'brouillon_invalide'))
        # contrôle positif : une adresse saine passe la validation et bute sur la boîte de démonstration (sans envoi)
        ok = self.s.brouillon_creer({'boite': 'pro', 'destinataires': ['ok@exemple.invalid'], 'objet': 'o', 'texte': 't'})
        self.assertEqual(self.erreur(lambda: self.s.envoi_apercu({'brouillon': ok['brouillon']['id']})),
                         (409, 'envoi_indisponible'))


# ---- Un envoi refusé en partie ne repart pas ----
class TestEnvoiPartiel(BaseEnvoi):
    def test_refus_partiel_clot_le_brouillon(self):
        self.smtp.refuser = {'refuse@destinataire.example'}
        b = self.neuf(dest=('client@destinataire.example', 'refuse@destinataire.example'))
        a = self.apercu(b['id'])
        self.assertEqual(self.erreur(lambda: self.executer(a)), (502, 'envoye_en_partie'))
        self.assertEqual(len(self.smtp.enveloppes), 1)
        self.assertEqual(self.smtp.enveloppes[0][1], ['client@destinataire.example'])
        self.assertEqual(self.s.brouillon({}, id=b['id'])['brouillon']['statut'], 'envoye')
        self.assertEqual(self.erreur(lambda: self.apercu(b['id'])), (409, 'brouillon_clos'))
        self.assertIn('envoi_partiel', self.journal_texte())
        self.assertEqual(len(self.smtp.enveloppes), 1)                                   # rien n'est reparti


# ---- Changer d'hôte oublie le secret ----
class TestHoteChangeSansMotDePasse(BaseDemo):
    def creer(self):
        f = {'nom_affiche': 'Essai', 'adresse': 'moi@exemple.invalid', 'prereglage': 'imap_generique', 'hote': '127.0.0.1',
             'port': 993, 'identifiant': 'moi', 'tls': 'implicite', 'delai_s': 5, 'hote_smtp': '127.0.0.1',
             'port_smtp': 465, 'mot_de_passe': 'Faux-Mdp-0001'}
        return self.s.boite_creer(f)['boite']['id']

    def test_hote_imap_ou_smtp_change_sans_mot_de_passe(self):
        for champ in ('hote', 'hote_smtp'):
            ident = self.creer()
            self.assertEqual(self.s._secrets[ident](), 'Faux-Mdp-0001')                    # contrôle positif
            self.s.boite_modifier({champ: 'serveur.autre.invalid'}, id=ident)
            with self.assertRaises(MotDePasseAttendu):          # la fonction que le connecteur appelle avant LOGIN
                self.s._secrets[ident]()
            self.assertEqual(self.s.boite_tester({'id': ident})['motif'], 'mot_de_passe_attendu')
            vue = next(b for b in self.s.boites({})['boites'] if b['id'] == ident)
            self.assertEqual(vue['mot_de_passe'], 'attendu', champ)
        self.assertIn('boite_secret_oublie', self.journal())

    def test_controles_positifs(self):
        ident = self.creer()
        self.s.boite_modifier({'nom_affiche': 'Autre nom'}, id=ident)                       # pas d'hôte changé
        self.assertEqual(self.s._secrets[ident](), 'Faux-Mdp-0001')
        self.s.boite_modifier({'hote': 'serveur.autre.invalid', 'mot_de_passe': 'Faux-Mdp-0002'}, id=ident)
        self.assertEqual(self.s._secrets[ident](), 'Faux-Mdp-0002')


# ---- lister_propositions limité aux boîtes confiées ----
class TestBoitesConfiees(BaseDemo):
    def test_seulement_les_boites_confiees(self):
        pro, perso = self.message('pro'), self.message('perso')
        lignes = [('p-pro', 'brouillon', pro, {'texte': 't'}), ('p-perso', 'brouillon', perso, {'texte': 't'}),
                  ('p-mixte', 'classement', None, {'operations': [{'message_id': pro}, {'message_id': perso}]}),
                  ('p-cl-pro', 'classement', None, {'operations': [{'message_id': pro}]}),
                  ('p-r-perso', 'regle', None, {'definition': {'si': {'champ': 'boite', 'op': 'egal', 'valeur': 'perso'}}}),
                  ('p-r-libre', 'regle', None, {'definition': {'si': {'champ': 'objet', 'op': 'contient', 'valeur': 'x'}}})]
        for i, n, m, c in lignes:
            self.cx.execute('INSERT INTO proposition_ia (id, nature, message_id, contenu, statut, cree_le) VALUES '
                            '(?,?,?,?,?,?)', (i, n, m, json.dumps(c), 'proposee', HORLOGE().isoformat()))
        outils = OutilsMail(self.dossier / 'donnees', horloge=HORLOGE, instant=lambda: 0.0)
        vus = {p['id'] for p in outils._lister_propositions(self.cx, ['pro'], {})[0]['propositions']}
        self.assertEqual(vus, {'p-pro', 'p-cl-pro', 'p-r-libre'})
        tous = {p['id'] for p in outils._lister_propositions(self.cx, ['pro', 'perso'], {})[0]['propositions']}
        self.assertEqual(tous, {i for i, _n, _m, _c in lignes})                       # contrôle positif


# ---- Python sans autorités de certification, dit au lancement, vérification jamais désactivée ----
class FauxContexte:
    def __init__(self, n):
        self.n = n

    def get_ca_certs(self):
        return [{}] * self.n


class TestD8(unittest.TestCase):
    def chemins(self, capath=None):
        return lambda: types.SimpleNamespace(capath=capath, openssl_capath='/chemin/absent/certs')

    def test_absentes_presentes_inconnu(self):
        e = etat_autorites(lambda: FauxContexte(0), self.chemins(), '3.13.15')
        self.assertEqual((e['etat'], e['autorites']), ('absentes', 0))
        self.assertIn('Install Certificates.command', e['texte'])
        self.assertIn('/usr/bin/python3', e['texte'])
        self.assertEqual(etat_autorites(lambda: FauxContexte(128), self.chemins(), '3.9.6')['etat'], 'presentes')
        with tempfile.TemporaryDirectory() as d:
            Path(d, 'abcd1234.0').write_text('x', encoding='utf-8')
            self.assertEqual(etat_autorites(lambda: FauxContexte(0), self.chemins(d), '3.13.15')['etat'], 'inconnu')

    def test_lanceur_le_dit_et_l_etat_le_rend(self):
        flux = io.StringIO()
        self.assertTrue(avertir_certificats(etat_autorites(lambda: FauxContexte(0), self.chemins(), '3.13.15'), flux))
        self.assertIn('ATTENTION', flux.getvalue())
        flux2 = io.StringIO()
        self.assertFalse(avertir_certificats(etat_autorites(lambda: FauxContexte(5), self.chemins(), '3.9.6'), flux2))
        self.assertEqual(flux2.getvalue(), '')
        with tempfile.TemporaryDirectory() as d:
            serveur, s = assembler(Path(d, 'donnees'))
            try:
                c = s.etat({})['certificats']
                self.assertEqual(set(c), {'etat', 'autorites', 'python', 'texte'})
                self.assertIn(c['etat'], ('presentes', 'absentes', 'inconnu'))
            finally:
                serveur.server_close()
                s.fermer()

    def test_verification_jamais_desactivee(self):
        c = ImapSmtp(reglage_depuis_prereglage('imap_generique', hote='127.0.0.1', port=1, identifiant='moi', delai_s=5))
        for ctx in (c._contexte_tls(), envoi_smtp._contexte_tls(None)):
            self.assertEqual((ctx.verify_mode, ctx.check_hostname), (ssl.CERT_REQUIRED, True))


if __name__ == '__main__':
    unittest.main()
