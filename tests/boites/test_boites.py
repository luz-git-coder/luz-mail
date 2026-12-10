# SPDX-License-Identifier: MIT
"""Boîtes IMAP ajoutées depuis la page, mot de passe au coffre (mode session par défaut), relève.
Contre le FAUX serveur IMAP de `tests/imap/` SEULEMENT (127.0.0.1, TLS réel, certificat jetable, mot de passe fictif).
Aucun vrai serveur, aucun vrai compte, et l'outil du trousseau n'est JAMAIS lancé : `subprocess.run` du module coffre
est remplacé par une fonction qui fait échouer le test s'il est appelé."""
from __future__ import annotations

import binascii
import json
import time
import os
import secrets
import signal
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mail.lancer import assembler
from mail.prise_ia import OutilsMail
from socle.mcp import Refus
from socle import coffre as module_coffre
from socle import http_local
from socle.http_local import ErreurHTTP
from tests import session_http
from tests.imap import faux_imap as fx
from tests.imap.test_imap import message

HOTE = '127.0.0.1'


def interdit(*a, **k):
    raise AssertionError('outil du trousseau appelé pendant un test')


def chercher(temoin, racine):
    """Fichiers (chemins relatifs) dont les octets contiennent le témoin, en clair ou en hexadécimal."""
    formes = (temoin.encode('utf-8'), binascii.hexlify(temoin.encode('utf-8')))
    trouves = []
    for p in Path(racine).rglob('*'):
        if p.is_file():
            octets = p.read_bytes()
            if any(f in octets for f in formes):
                trouves.append(str(p.relative_to(racine)))
    return trouves


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not fx.openssl_disponible():
            raise unittest.SkipTest('openssl absent : tests TLS non joués (⚪)')
        cls.tmp_cert = fx.DossierTemporaire()
        cls.cert, cls.cle = fx.fabriquer_certificat(cls.tmp_cert.chemin, 'serveur')

    @classmethod
    def tearDownClass(cls):
        cls.tmp_cert.retirer()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.a_fermer = []
        garde = mock.patch.object(module_coffre.subprocess, 'run', side_effect=interdit)
        garde.start()
        self.a_fermer.append(garde.stop)

    def tearDown(self):
        for f in reversed(self.a_fermer):
            f()
        self.tmp.cleanup()

    def faux(self, mdp=None, n=3):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, mot_de_passe=mdp)
        self.a_fermer.append(s.arreter)
        for i in range(1, n + 1):
            s.boites['INBOX'].ajouter(message(i))
        return s

    def services(self, sous='donnees', coffre=None, demo=False):
        serveur, svc = assembler(Path(self.tmp.name, sous), demo=demo, coffre=coffre)
        self.a_fermer += [serveur.server_close, svc.fermer]
        return svc

    def formulaire(self, s, mdp=fx.MOT_DE_PASSE, **autres):
        f = {'nom_affiche': 'Essai', 'adresse': 'moi@exemple.invalid', 'prereglage': 'imap_generique', 'hote': HOTE,
             'port': s.port, 'identifiant': fx.IDENTIFIANT, 'tls': 'implicite', 'fichier_ca': self.cert,
             'delai_s': 5, 'mot_de_passe': mdp}
        f.update(autres)
        return f


class TestCoffreParDefaut(Base):
    def test_defaut_session_sans_coffre_global(self):
        svc = self.services()
        self.assertIsInstance(svc.coffre, module_coffre.CoffreSession)
        self.assertEqual((svc.etat({})['coffre'], svc.reglages({})['coffre_en_service']), ('session', 'session'))
        self.assertIsNone(module_coffre._defaut)     # le coffre global du module (qui choisirait le trousseau) jamais ouvert

    def test_trousseau_seulement_si_choisi_et_disponible(self):
        svc = self.services()
        svc.reglages_modifier({'coffre': 'trousseau'})
        svc.fermer()
        faux = type('FauxTrousseau', (), {'moteur': 'trousseau-macos'})
        with mock.patch.object(module_coffre, 'CoffreTrousseau', faux), \
                mock.patch.object(module_coffre, 'choisir_moteur', return_value='trousseau-macos'):
            self.assertIsInstance(self.services().coffre, faux)
        with mock.patch.object(module_coffre, 'choisir_moteur', return_value='session'):
            self.assertIsInstance(self.services().coffre, module_coffre.CoffreSession)


class TestAjoutEtReleve(Base):
    def test_ajout_puis_releve_sans_marquer_lu_ni_supprimer(self):
        s = self.faux()
        svc = self.services()
        b = svc.boite_creer(self.formulaire(s))['boite']
        self.assertEqual((b['connecteur'], b['mot_de_passe'], b['active']), ('imap_smtp', 'present', True))
        self.assertEqual(b['reglage']['identifiant'], fx.IDENTIFIANT)
        self.assertNotIn('mot_de_passe', b['reglage'])
        r = svc.releve({})
        self.assertEqual((r['nouveaux'], r['erreurs']), (3, []))
        lignes = ' | '.join(s.commandes).upper()
        for mot in ('STORE', 'EXPUNGE', 'MOVE', 'COPY', 'DELETE', 'APPEND'):
            self.assertNotIn(' ' + mot + ' ', ' ' + lignes + ' ', mot)
        self.assertIn('EXAMINE', lignes)                               # dossier ouvert en lecture seule
        self.assertEqual(svc.boites({})['boites'][0]['non_lus'], 3)    # rien n'a été marqué lu

    def test_tester_ne_sauve_rien(self):
        s = self.faux()
        svc = self.services()
        self.assertEqual(svc.boite_tester(self.formulaire(s)), {'connexion': 'reussie', 'dossiers': 1})
        self.assertEqual((svc.etat({})['boites'], repr(svc.coffre)), (0, '<CoffreSession 0 secret(s)>'))

    def test_connexion_refusee_lisible(self):
        s = self.faux()
        svc = self.services()
        r = svc.boite_tester(self.formulaire(s, mdp='Faux-Mdp-0000'))
        self.assertEqual((r['connexion'], r['motif']), ('refusee', 'authentification_refusee'))
        self.assertIn('refusé', r['detail'])
        ident = svc.boite_creer(self.formulaire(s, mdp='Faux-Mdp-0000'))['boite']['id']
        svc.releve({})
        b = svc._vue_boite(ident)
        self.assertEqual((b['etat'], b['motif']), ('erreur', 'authentification_refusee'))
        s.arreter()                                                    # serveur arrêté : injoignable
        self.assertEqual(svc.boite_tester({'id': ident})['motif'], 'serveur_indisponible')

    def test_formulaire_refuse_sans_renvoyer_la_valeur(self):
        s = self.faux()
        svc = self.services()
        cas = [({'champ_piege_Xy7': 'v'}, 'champ_inconnu'), ({'port': 0}, 'reglage_invalide'),
               ({'tls': 'aucun'}, 'reglage_invalide'), ({'mot_de_passe': 'a\nb'}, 'mot_de_passe_invalide'),
               ({'mot_de_passe': ''}, 'mot_de_passe_invalide'), ({'adresse': 'pas une adresse'}, 'reglage_invalide'),
               ({'prereglage': 'proton_bridge', 'fichier_ca': None}, 'reglage_invalide'),
               ({'fichier_ca': '/chemin/absent.crt'}, 'reglage_invalide'), ({'identifiant': ''}, 'reglage_invalide')]
        for modif, code in cas:
            with self.assertRaises(ErreurHTTP) as e:
                svc.boite_creer(self.formulaire(s, **modif))
            self.assertEqual(e.exception.code, code, modif)
            self.assertNotIn('Xy7', e.exception.detail)
            self.assertNotIn(fx.MOT_DE_PASSE, e.exception.detail)
        with self.assertRaises(ErreurHTTP) as e:
            f = self.formulaire(s)
            del f['identifiant']
            svc.boite_creer(f)
        self.assertEqual(e.exception.detail, 'À corriger : identifiant')
        self.assertEqual(svc.etat({})['boites'], 0)


class TestModeSessionEtRetrait(Base):
    def test_lancement_suivant_demande_le_mot_de_passe_sans_se_connecter(self):
        s = self.faux()
        svc = self.services()
        ident = svc.boite_creer(self.formulaire(s))['boite']['id']
        svc.fermer()
        svc2 = self.services()                                         # nouveau lancement, coffre session vide
        self.assertEqual(svc2._vue_boite(ident)['mot_de_passe'], 'attendu')
        avant = len(s.commandes)
        r = svc2.releve({})
        # L'erreur porte aussi `motif` et `detail`
        self.assertEqual([{k: e[k] for k in ('boite', 'erreur', 'motif')} for e in r['erreurs']],
                         [{'boite': ident, 'erreur': 'MotDePasseAttendu', 'motif': 'mot_de_passe_attendu'}])
        self.assertEqual(len(s.commandes), avant)                      # aucune connexion
        self.assertEqual(svc2._vue_boite(ident)['motif'], 'mot_de_passe_attendu')
        self.assertEqual(svc2.boite_tester({'id': ident})['motif'], 'mot_de_passe_attendu')
        self.assertEqual(len(s.commandes), avant)
        svc2.boite_mot_de_passe({'mot_de_passe': fx.MOT_DE_PASSE}, id=ident)
        self.assertEqual(svc2._vue_boite(ident)['mot_de_passe'], 'present')
        self.assertEqual(svc2.releve({})['nouveaux'], 3)

    def test_retrait_oublie_le_secret(self):
        s = self.faux()
        svc = self.services()
        ident = svc.boite_creer(self.formulaire(s))['boite']['id']
        self.assertTrue(svc.coffre.existe('boite:' + ident))
        with self.assertRaises(ErreurHTTP):
            svc.boite_retirer({}, id=ident)
        self.assertEqual(svc.boite_retirer({'confirmation': 'RETIRER'}, id=ident),
                         {'retiree': True, 'secret_oublie': True})
        self.assertFalse(svc.coffre.existe('boite:' + ident))
        b = svc._vue_boite(ident)
        self.assertEqual((b['etat'], b['active'], b['reglage']), ('desactivee', False, None))
        avant = len(s.commandes)
        svc.releve({})
        self.assertEqual(len(s.commandes), avant)
        with self.assertRaises(ErreurHTTP) as e:
            svc.boite_modifier({'nom_affiche': 'x'}, id=ident)
        self.assertEqual(e.exception.statut, 404)
        svc.fermer()
        self.assertNotIn(ident, self.services().connecteurs)          # pas rebranchée au lancement suivant

    def test_tout_effacer_oublie_les_secrets(self):
        s = self.faux()
        svc = self.services()
        svc.boite_creer(self.formulaire(s))
        r = svc.donnees_effacer({'confirmation': 'EFFACER'})
        self.assertEqual((r['secrets_oublies'], repr(svc.coffre)), (1, '<CoffreSession 0 secret(s)>'))

    def test_modifier_garde_ou_remplace_le_secret(self):
        s = self.faux(mdp='Mdp-Neuf-1234')
        svc = self.services()
        ident = svc.boite_creer(self.formulaire(s, mdp='Mdp-Ancien-1234'))['boite']['id']
        svc.boite_modifier({'nom_affiche': 'Renommée'}, id=ident)
        self.assertEqual(svc.coffre.lire('boite:' + ident), 'Mdp-Ancien-1234')
        svc.boite_modifier({'mot_de_passe': 'Mdp-Neuf-1234'}, id=ident)
        self.assertEqual(svc.releve({})['nouveaux'], 3)


@unittest.skipIf(os.name == 'nt', 'POSIX seulement (SIGTERM)')
class TestRetraitSortDeLAssistant(Base):
    """Une boîte retirée sort de la liste confiée et la prise ne lit plus ses messages."""

    def preparer(self, confier_perso=True):
        s = self.faux()
        svc = self.services(demo=True)
        ident = svc.boite_creer(self.formulaire(s))['boite']['id']
        svc.releve({})
        confiees = [ident, 'perso'] if confier_perso else [ident]
        svc.assistant_activer({'actif': True, 'boites': confiees,
                               'acceptation': svc.assistant({})['version_acceptation']})
        return svc, ident

    def prise(self):
        return OutilsMail(Path(self.tmp.name, 'donnees'))

    def ia_boites(self, svc):
        return json.loads(svc.cx.execute("SELECT valeur FROM reglage WHERE cle = 'ia_boites'").fetchone()[0])

    def test_retrait_retire_de_la_liste_et_de_la_lecture(self):
        svc, ident = self.preparer()
        avant = self.prise()
        self.assertIn(ident, {b['id'] for b in avant.appeler('lister_boites', {})['boites']})          # témoin
        self.assertEqual(len(avant.appeler('lister_messages', {'boite': ident})['messages']), 3)       # témoin
        perso = len(avant.appeler('lister_messages', {'boite': 'perso'})['messages'])
        self.assertGreater(perso, 0)
        svc.boite_retirer({'confirmation': 'RETIRER'}, id=ident)
        self.assertEqual(self.ia_boites(svc), ['perso'])
        apres = self.prise()
        self.assertEqual({b['id'] for b in apres.appeler('lister_boites', {})['boites']}, {'perso'})
        self.assertEqual(len(apres.appeler('lister_messages', {})['messages']), perso)
        with self.assertRaises(Refus):
            apres.appeler('lister_messages', {'boite': ident})
        with self.assertRaises(ErreurHTTP):                         # une boîte retirée ne se confie plus
            svc.assistant_activer({'actif': True, 'boites': [ident],
                                   'acceptation': svc.assistant({})['version_acceptation']})

    def test_derniere_boite_retiree_eteint_la_prise(self):
        svc, ident = self.preparer(confier_perso=False)
        self.assertEqual(len(self.prise().appeler('lister_messages', {})['messages']), 3)            # témoin
        svc.boite_retirer({'confirmation': 'RETIRER'}, id=ident)
        self.assertEqual(self.ia_boites(svc), [])
        self.assertFalse(svc.assistant({})['active'])
        with self.assertRaises(Refus):
            self.prise().appeler('lister_messages', {})

    def test_base_ancienne_boite_retiree_encore_confiee(self):
        svc, ident = self.preparer()
        svc.boite_retirer({'confirmation': 'RETIRER'}, id=ident)
        # base d'avant le correctif : la boîte retirée est restée dans la liste confiée
        svc.cx.execute("UPDATE reglage SET valeur = ? WHERE cle = 'ia_boites'", (json.dumps([ident, 'perso']),))
        p = self.prise()
        self.assertEqual({b['id'] for b in p.appeler('lister_boites', {})['boites']}, {'perso'})
        with self.assertRaises(Refus):
            p.appeler('lister_messages', {'boite': ident})


class TestMotDePasseNullePart(Base):
    """Vrai processus `mail.lancer` : le témoin n'est ni dans une réponse, ni dans un fichier du dossier de données
    (base, -wal, journal), ni sur la sortie du processus ; contrôle positif : la recherche le trouve s'il est posé."""

    def test_temoin_absent_partout(self):
        temoin = 'Temoin-' + secrets.token_hex(12)
        s = self.faux(mdp=temoin)
        d = Path(self.tmp.name, 'donnees')
        proc, port = session_http.lancer(['mail.lancer', '--donnees', str(d)])
        try:
            req = session_http.requete
            e = session_http.ECRITURE
            statut, corps = req(port, 'POST', '/api/boites', self.formulaire(s, mdp=temoin), e)
            self.assertEqual(statut, 200, corps)
            ident = json.loads(corps)['boite']['id']
            reponses = [corps]
            for chemin, donnees in (('/api/boites/tester', {'id': ident}), ('/api/releve', {}),
                                    ('/api/boites/%s/mot-de-passe' % ident, {'mot_de_passe': temoin}),
                                    ('/api/boites/%s/modifier' % ident, {'nom_affiche': 'B'})):
                statut, corps = req(port, 'POST', chemin, donnees, e)
                self.assertEqual(statut, 202 if chemin == '/api/releve' else 200, (chemin, corps))
                if chemin == '/api/releve':      # la relève tourne à part : son résultat est lu dans son état
                    for _ in range(200):
                        corps = req(port, 'GET', '/api/releve/etat')[1]
                        if json.loads(corps)['etat'] != 'en_cours':
                            break
                        time.sleep(0.05)
                    reponses.append(corps)         # l'état entier, lu lui aussi
                    corps = json.dumps(json.loads(corps)['resultat']).encode()
                reponses.append(corps)
            self.assertEqual(json.loads(reponses[3])['nouveaux'], 3)
            for chemin in ('/api/etat', '/api/boites', '/api/boites/prereglages', '/api/messages', '/api/journal',
                           '/api/reglages', '/api/etiquettes', '/api/regles', '/api/passes', '/api/assistant'):
                statut, corps = req(port, 'GET', chemin)
                self.assertEqual(statut, 200, chemin)
                reponses.append(corps)
            self.assertEqual(json.loads(req(port, 'GET', '/api/boites')[1])['boites'][0]['mot_de_passe'], 'present')
            self.assertEqual(json.loads(req(port, 'GET', '/api/etat')[1])['coffre'], 'session')   # processus enfant : session
            for r in reponses:
                self.assertNotIn(temoin.encode(), r)
            self.assertEqual(chercher(temoin, d), [])                  # base, -wal, journal, port : pendant
        finally:
            os.kill(proc.pid, signal.SIGTERM)
            sortie, erreurs = proc.communicate(timeout=15)
        self.assertEqual(proc.returncode, 0)
        self.assertNotIn(temoin.encode(), sortie + erreurs)
        self.assertEqual(chercher(temoin, d), [])                      # après l'arrêt
        self.assertGreater(len(list(d.rglob('*'))), 1)
        with tempfile.TemporaryDirectory() as t:                       # contrôle positif de la recherche
            Path(t, 'x.bin').write_bytes(b'..' + binascii.hexlify(temoin.encode()) + b'..')
            self.assertEqual(chercher(temoin, t), ['x.bin'])

    def test_repr_sans_secret(self):
        s = self.faux()
        svc = self.services()
        ident = svc.boite_creer(self.formulaire(s))['boite']['id']
        for objet in (svc.coffre, svc.connecteurs[ident], svc._contexte(ident)):
            self.assertNotIn(fx.MOT_DE_PASSE, repr(objet))


class TestRestes(unittest.TestCase):
    def test_cookie_propre_a_l_application(self):
        # Préfixe propre à l'application, nom complet propre à l'instance (port compris).
        self.assertEqual(http_local.COOKIE, 'luz_mail_session_')

    def test_prise_filtre_regles_et_etiquettes_par_boite_confiee(self):
        with tempfile.TemporaryDirectory() as t:
            serveur, svc = assembler(Path(t), demo=True, coffre=module_coffre.CoffreSession())
            try:
                base = json.loads(Path('contrats/regles-exemples.json').read_text(encoding='utf-8'))['regles'][0]
                for nom, cond in (('Seule-perso', {'champ': 'boite', 'op': 'egal', 'valeur': 'perso'}),
                                  ('Dans-les-deux', {'champ': 'boite', 'op': 'dans', 'valeur': ['pro', 'perso']}),
                                  ('Seule-pro', {'champ': 'boite', 'op': 'egal', 'valeur': 'pro'})):
                    svc.ajouter_regle(dict(base, nom=nom, si={'tout': [cond]}))
                m_perso = svc.cx.execute("SELECT id FROM message WHERE boite_id = 'perso' LIMIT 1").fetchone()[0]
                m_pro = svc.cx.execute("SELECT id FROM message WHERE boite_id = 'pro' LIMIT 1").fetchone()[0]
                svc._poser_etiquette(m_perso, 'Etiquette-perso', 'utilisateur')
                svc._poser_etiquette(m_pro, 'Etiquette-pro', 'utilisateur')
                o = OutilsMail.__new__(OutilsMail)
                noms = lambda c: {r['nom'] for r in o._lire_regles(svc.cx, c, {})[0]['regles']}  # noqa: E731
                self.assertNotIn('Seule-perso', noms(['pro']))
                self.assertNotIn('Dans-les-deux', noms(['pro']))
                self.assertIn('Seule-pro', noms(['pro']))
                self.assertTrue({'Seule-perso', 'Dans-les-deux', 'Seule-pro'} <= noms(['pro', 'perso']))   # témoin
                etiq = lambda c: o._lister_etiquettes(svc.cx, c, {})[0]['etiquettes']  # noqa: E731
                self.assertEqual(etiq(['pro']), ['Etiquette-pro'])
                self.assertEqual(etiq(['pro', 'perso']), ['Etiquette-perso', 'Etiquette-pro'])           # témoin
            finally:
                serveur.server_close()
                svc.fermer()


class TestInterfaceBoites(unittest.TestCase):
    """Page : champ masqué, jamais gardé par le navigateur, jamais dans une adresse ; mode session expliqué."""

    def test_champ_mot_de_passe(self):
        html = Path('mail/web/index.html').read_text(encoding='utf-8')
        js = Path('mail/web/app.js').read_text(encoding='utf-8')
        self.assertIn('<input type="password" id="boite-mdp" autocomplete="new-password">', html)
        for texte in ('Tester la connexion', 'Mots de passe à saisir', 'Mode session, par défaut', 'essayé une fois sur un Mac',
                      'Relève automatique'):
            self.assertIn(texte, html)
        self.assertNotIn('Bientôt', html.split('id="ecran-boites"')[1].split('</section>')[0])
        self.assertIn("champ.type = 'password'", js)
        self.assertIn('son mot de passe pour ce lancement : écran Boîtes', js)       # dit au lancement, sur toute vue
        self.assertIn("x.erreur === 'MotDePasseAttendu'", js)                       # et dans le bilan de relève
        self.assertEqual(js.count("$('boite-mdp').value = '';"), 2)          # vidé après envoi (et au remplissage)
        # le stockage du navigateur ne passe que par `memoire()` (2 appels dans sa définition), jamais pour un secret
        self.assertEqual((js.count('localStorage'), js.count('sessionStorage')), (2, 0))
        for motif in (r"memoire\([^)]*(mdp|mot_de_passe|passe)", r"requete:\s*\{[^}]*mot_de_passe"):
            self.assertIsNone(__import__('re').search(motif, js), motif)

    def test_formulaire_homogene_et_replie(self):
        """Trois champs sans le style commun, tout en pleine largeur."""
        import re
        html = Path('mail/web/index.html').read_text(encoding='utf-8')
        js = Path('mail/web/app.js').read_text(encoding='utf-8')
        css = Path('mail/web/style.css').read_text(encoding='utf-8')
        regle = re.search(r'\n(input\[type="text"\][^{]*)\{', css).group(1)
        types = set(re.findall(r'input\[type="(\w+)"\]', regle))
        form = html.split('<form id="form-boite"')[1].split('</form>')[0]
        self.assertTrue(set(re.findall(r'<input type="(\w+)"', form)) <= types)        # chaque champ du formulaire
        self.assertTrue({'email', 'number', 'password'} <= types)
        self.assertIn('.grille-form { display: grid; grid-template-columns: repeat(2', css)
        avances = form.split('<details class="avances plein" id="boite-avances">')[1].split('</details>')[0]
        # Le nom de connexion, déduit de
        # l'adresse, passe dans les réglages avancés ; les autres témoins restent visibles.
        for ident in ('boite-port', 'boite-tls', 'boite-certificat', 'boite-note', 'boite-identifiant'):
            self.assertIn('id="%s"' % ident, avances)
        for ident in ('boite-nom', 'boite-adresse', 'boite-hote', 'boite-mdp'):
            self.assertNotIn('id="%s"' % ident, avances)                                 # témoin : restent visibles
        self.assertIn("if (p.certificat_requis) $('boite-avances').open = true;", js)   # obligatoire = jamais caché
        self.assertNotIn('current-password', js + html)                                   # aucun pré-remplissage
