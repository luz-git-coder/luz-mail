# SPDX-License-Identifier: MIT
"""Routes de l'interface (journal, réglages, boîtes enrichies, messages
filtrés / triés / paginés, opérations groupées annulables) et durcissement (page non encadrable, `fullmatch`,
journal filtré, identifiant encodé dans le chemin). Données FICTIVES (boîtes de démonstration), 127.0.0.1 seulement."""
from __future__ import annotations

import ast
import json
import os
import re
import signal
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from mail.lancer import assembler
from socle.http_local import ErreurHTTP
from tests.lanceur.test_serveur import RACINE, demarrer, requete
from tests.session_http import ECRITURE

HORLOGE = lambda: datetime(2026, 12, 7, 18, 0, tzinfo=timezone.utc)  # noqa: E731
SECRET_TEMOIN = 'Temoin-Secret-9Zq'
CORPS_TEMOIN = 'Corps-Temoin-de-Message-4Wx'


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.serveur, self.s = assembler(self.tmp.name, demo=True, horloge=HORLOGE)

    def tearDown(self):
        self.serveur.server_close()
        self.s.fermer()
        self.tmp.cleanup()

    def journal_fichier(self):
        return (Path(self.tmp.name) / 'journal' / 'journal.jsonl').read_text(encoding='utf-8')


class TestRoutesInterface(Base):
    def test_boites_enrichies(self):
        boites = {b['id']: b for b in self.s.boites({})['boites']}
        pro = boites['pro']
        self.assertEqual((pro['nom_affiche'], pro['messages'], pro['non_lus']), ('Boîte pro (fictive)', 5, 5))
        self.assertEqual(boites['perso']['non_lus'], 1)
        inbox = [d for d in pro['dossiers'] if d['nom'] == 'INBOX'][0]
        self.assertEqual((inbox['role'], inbox['messages'], inbox['non_lus']), ('reception', 5, 5))
        self.assertNotIn('ref_secret', pro)

    def test_messages_filtre_tri_pagination(self):
        r = self.s.messages({'boite': 'pro', 'dossier': 'INBOX', 'tri': 'date_asc', 'limite': '2', 'decalage': '1'})
        self.assertEqual((r['total'], r['limite'], r['decalage']), (5, 2, 1))
        self.assertEqual([m['objet'] for m in r['messages']], ['Point sur le projet', 'La newsletter de décembre'])
        self.assertEqual(self.s.messages({'dossier': 'Inexistant'})['total'], 0)
        tri = [m['expediteur'] for m in self.s.messages({'tri': 'expediteur_asc'})['messages']]
        self.assertEqual(tri, sorted(tri))
        defaut = self.s.messages({})['messages']
        self.assertEqual(defaut[0]['objet'], 'Urgent : action requise')   # défaut inchangé : date décroissante
        for mauvais in ({'tri': 'id; DROP'}, {'decalage': '-1'}, {'decalage': 'x'}, {'dossier': 'x' * 201}):
            with self.assertRaises(ErreurHTTP) as e:
                self.s.messages(mauvais)
            self.assertEqual(e.exception.statut, 422, mauvais)

    def test_reglages_liste_fermee_et_gardes(self):
        self.assertEqual(self.s.reglages({}), {'reglages': {'theme': 'systeme', 'coffre': 'session', 'releve_auto': '0',
                                                       'envoi': 'desactive', 'langue': 'fr'},   # envoi éteint par défaut
                                               'coffre_en_service': 'session'})
        self.assertEqual(self.s.reglages_modifier({'theme': 'sombre'})['reglages']['theme'], 'sombre')
        for mauvais, code in (({'theme': 'rose'}, 'reglage_invalide'), ({'couleur': 'x'}, 'reglage_inconnu'),
                              ({}, 'rien_a_modifier')):
            with self.assertRaises(ErreurHTTP) as e:
                self.s.reglages_modifier(mauvais)
            self.assertEqual(e.exception.code, code)
        self.serveur.server_close()
        self.s.fermer()
        self.serveur, self.s = assembler(self.tmp.name, demo=True, horloge=HORLOGE)   # nouveau lancement
        self.assertEqual(self.s.reglages({})['reglages']['theme'], 'sombre')

    def test_groupe_applique_puis_annule_par_la_voie_du_tri(self):
        ids = [m['id'] for m in self.s.messages({'boite': 'pro'})['messages']][:3]
        plan = self.s.groupe_apercu({'messages': ids, 'action': 'etiqueter', 'etiquette': 'Lot'})
        self.assertEqual(len(plan['operations']), 3)
        self.assertTrue(all(o['regle'] == 'manuel' for o in plan['operations']))
        r = self.s.tri_appliquer({'jeton': plan['jeton'], 'empreinte': plan['empreinte']}, id=plan['passe'])
        self.assertEqual(r['appliquees'], 3)
        self.assertTrue(all('Lot' in self.s._vue(i)['etiquettes'] for i in ids))
        a = self.s.tri_apercu_annulation({}, id=plan['passe'])
        self.assertEqual(self.s.tri_annuler({'jeton': a['jeton']}, id=plan['passe'])['annulees'], 3)
        self.assertTrue(all('Lot' not in self.s._vue(i)['etiquettes'] for i in ids))
        entrees = self.s.journal_lire({'limite': '50'})['entrees']
        ops = [e for e in entrees if e['evenement'] == 'operation_appliquee']
        self.assertEqual(len(ops), 3)
        self.assertTrue(all(e['auteur'] == 'utilisateur' and e['categorie'] == 'operation' for e in ops))
        # étiquette posée par un groupe = geste de l'utilisateur (pas d'une règle)
        plan = self.s.groupe_apercu({'messages': ids[:1], 'action': 'marquer_lu'})
        self.s.tri_appliquer({'jeton': plan['jeton'], 'empreinte': plan['empreinte']}, id=plan['passe'])
        self.assertTrue(self.s._vue(ids[0])['lu'])

    def test_groupe_plan_perime_et_refus(self):
        ids = [m['id'] for m in self.s.messages({'boite': 'pro'})['messages']][:2]
        plan = self.s.groupe_apercu({'messages': ids, 'action': 'marquer_lu'})
        self.s._executer(self.s._vue(ids[0]), 'marquer_lu', {}, 'utilisateur')   # l'état change entre-temps
        with self.assertRaises(ErreurHTTP) as e:
            self.s.tri_appliquer({'jeton': plan['jeton'], 'empreinte': plan['empreinte']}, id=plan['passe'])
        self.assertEqual((e.exception.statut, e.exception.code), (409, 'plan_perime'))
        for mauvais, statut in (({'messages': ['inconnu:x'], 'action': 'marquer_lu'}, 404),
                                ({'messages': ids, 'action': 'supprimer'}, 422),
                                ({'messages': ids, 'action': 'deplacer', 'dossier': 'X'}, 422),
                                ({'messages': [], 'action': 'marquer_lu'}, 422),
                                ({'messages': ids + ids[:1], 'action': 'marquer_lu'}, 422),
                                ({'messages': ids, 'action': 'etiqueter'}, 422)):
            with self.assertRaises(ErreurHTTP) as e:
                self.s.groupe_apercu(mauvais)
            self.assertEqual(e.exception.statut, statut, mauvais)

    def test_journal_auteurs_et_limite(self):
        mid = self.s.messages({})['messages'][0]['id']
        self.s.message_etiqueter({'etiquette': 'Main'}, id=mid)
        exemple = json.loads((RACINE / 'contrats' / 'regles-exemples.json').read_text(encoding='utf-8'))['regles'][0]
        self.s.regle_creer({'definition': exemple})
        entrees = self.s.journal_lire({})['entrees']
        self.assertEqual(entrees[0]['evenement'], 'regle_creee')
        self.assertEqual(entrees[0]['categorie'], 'regle')
        self.assertEqual(entrees[1]['categorie'], 'etiquette')
        self.assertEqual(entrees[1]['auteur'], 'utilisateur')
        self.assertIn('releve', [e['categorie'] for e in entrees])
        self.assertEqual(len(self.s.journal_lire({'limite': '1'})['entrees']), 1)
        for mauvais in ('0', '501', 'x'):
            with self.assertRaises(ErreurHTTP):
                self.s.journal_lire({'limite': mauvais})


class TestBandeauCompte(Base):
    def test_bandeau_compte_comme_la_liste(self):
        """Le bandeau du haut compte les messages comme la boîte unifiée : sans corbeille ni indésirables."""
        self.s.releve({})
        mid = self.s.messages({})['messages'][0]['id']
        a = self.s.corbeille_apercu({'messages': [mid]})
        self.s.corbeille_executer({'messages': [mid], 'jeton': a['jeton'], 'empreinte': a['empreinte']})
        tous = self.s.cx.execute('SELECT count(*) FROM message').fetchone()[0]
        liste = self.s.messages({})['total']
        self.assertEqual(liste, tous - 1)   # le message mis à la corbeille sort de la liste
        self.assertEqual(self.s.etat({})['messages'], liste)


class TestJournalFiltre(Base):
    """Liste blanche de clés, appliquée aux DEUX journaux (base et fichier), y compris celui des connecteurs."""

    def test_secret_et_corps_n_entrent_jamais(self):
        with self.s.cx:
            self.s._noter('essai_filtre', regle='r-temoin', mot_de_passe=SECRET_TEMOIN, corps=CORPS_TEMOIN,
                          texte=CORPS_TEMOIN, parametres={'jeton': SECRET_TEMOIN, 'etiquette': 'ok'})
        self.s._contexte('pro').journal('imap_connexion', hote='h.example', password=SECRET_TEMOIN,
                                        contenu=CORPS_TEMOIN)
        base = json.dumps(self.s.cx.execute('SELECT details FROM journal_action').fetchall())
        fichier = self.journal_fichier()
        for texte in (base, fichier):
            self.assertNotIn(SECRET_TEMOIN, texte)
            self.assertNotIn(CORPS_TEMOIN, texte)
            self.assertIn('r-temoin', texte)          # contrôle positif : la clé permise passe
        self.assertIn('h.example', fichier)
        derniere = json.loads(self.s.cx.execute('SELECT details FROM journal_action ORDER BY id DESC LIMIT 1')
                              .fetchone()[0])
        self.assertEqual(derniere['cles_retirees'], 3)
        self.assertEqual(derniere['parametres'], {'jeton': '***', 'etiquette': 'ok'})

    def test_valeur_longue_coupee(self):
        with self.s.cx:
            self.s._noter('essai_long', nom='n' * 1000)
        d = json.loads(self.s.cx.execute('SELECT details FROM journal_action ORDER BY id DESC LIMIT 1').fetchone()[0])
        self.assertEqual(len(d['nom']), 300)


class TestValidationsPleines(unittest.TestCase):
    """Un saut de ligne final n'est plus accepté ; aucun motif `^…$` ne reste dans le code."""

    def test_saut_de_ligne_final_refuse(self):
        from mail import connecteur, services
        from mail.connecteurs import imap_smtp
        self.assertIsNone(services._RE_BOITE.fullmatch('pro\n'))
        self.assertIsNone(services._RE_DOSSIER_SUR.fullmatch('INBOX\n'))
        self.assertIsNone(connecteur._RE_ADRESSE.fullmatch('a@b.example\n'))
        self.assertIsNone(imap_smtp._RE_ATOME_ETIQUETTE.fullmatch('x\n'))
        self.assertIsNotNone(imap_smtp._RE_ATOME_ETIQUETTE.fullmatch('x'))     # contrôle positif
        r = imap_smtp.reglage_depuis_prereglage('imap_generique', hote='imap.exemple.org\n', port=993, identifiant='u')
        self.assertTrue(imap_smtp.verifier_reglage(r))
        r = imap_smtp.reglage_depuis_prereglage('imap_generique', hote='imap.exemple.org', port=993, identifiant='u')
        self.assertFalse(imap_smtp.verifier_reglage(r))
        with tempfile.TemporaryDirectory() as d:
            from mail.connecteurs.factice import Factice
            with self.assertRaises(ValueError):
                services.Services(Path(d, 'b.sqlite'), Path(d, 'j'), [('pro\n', 'n', 'a@b.example', Factice(()))])

    def test_aucun_motif_ancre_par_dollar(self):
        fautifs = []
        for p in [p for d in ('mail', 'socle') for p in (RACINE / d).rglob('*.py')]:
            for n in ast.walk(ast.parse(p.read_text(encoding='utf-8'))):
                if isinstance(n, ast.Call) and getattr(n.func, 'attr', '') in ('compile', 'match', 'fullmatch', 'search'):
                    for a in n.args[:1]:
                        if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value.endswith('$'):
                            fautifs.append('%s:%d' % (p.name, n.lineno))
        self.assertEqual(fautifs, [])


@unittest.skipIf(os.name == 'nt', 'POSIX seulement (SIGTERM)')
class TestHttpFinitions(unittest.TestCase):
    """Vrai processus (`mail.lancer --demo`) : en-têtes de sécurité sur toutes les réponses ; identifiant encodé."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.proc, cls.port = demarrer(cls.tmp.name, demo=True)
        page = requete(cls.port, 'GET', '/')[1]
        cls.jeton = ECRITURE

    @classmethod
    def tearDownClass(cls):
        if cls.proc.poll() is None:
            os.kill(cls.proc.pid, signal.SIGTERM)
            cls.proc.wait(timeout=10)
        cls.proc.stdout.close()
        cls.proc.stderr.close()
        cls.tmp.cleanup()

    def entetes(self, methode, chemin, entetes=None, corps=None):
        import http.client
        cx = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        h = {'Host': '127.0.0.1:%d' % self.port}
        h.update(entetes or {})
        cx.request(methode, chemin, body=corps, headers=h)
        r = cx.getresponse()
        r.read()
        cx.close()
        return r.status, r.getheaders()

    def test_page_non_encadrable_sur_toutes_les_reponses(self):
        cas = [('GET', '/', None), ('GET', '/app.js', None), ('GET', '/api/etat', None), ('GET', '/api/inconnue', None),
               ('POST', '/api/releve', None), ('HEAD', '/', None), ('OPTIONS', '/', None), ('PUT', '/', None),
               ('GET', '/', {'Host': 'ailleurs.example'}), ('TRACE', '/', None)]
        vus = 0
        for methode, chemin, h in cas:
            statut, entetes = self.entetes(methode, chemin, h)
            csp = [v for k, v in entetes if k.lower() == 'content-security-policy']
            xfo = [v for k, v in entetes if k.lower() == 'x-frame-options']
            self.assertEqual(csp, ["default-src 'self'; frame-ancestors 'none'"], (methode, chemin, statut))
            self.assertEqual(xfo, ['DENY'], (methode, chemin, statut))
            vus += 1
        self.assertEqual(vus, len(cas))
        self.assertEqual(self.entetes('HEAD', '/')[0], 405)
        self.assertEqual(self.entetes('TRACE', '/')[0], 501)   # réponse fabriquée par la bibliothèque (`send_error`)

    def test_identifiant_encode_decode_sans_traversee(self):
        mid = json.loads(requete(self.port, 'GET', '/api/messages?boite=pro')[1])['messages'][0]['id']
        self.assertIn(':', mid)
        statut, corps = requete(self.port, 'GET', '/api/messages/' + quote(mid, safe=''))
        self.assertEqual((statut, json.loads(corps)['id']), (200, mid))
        statut, corps = requete(self.port, 'POST', '/api/messages/%s/etiquettes' % quote(mid, safe=''),
                                {'etiquette': 'Encode'}, self.jeton)
        self.assertEqual(statut, 200)
        for mauvais in ('pro%2FINBOX', 'pro%252F', 'pro%00', '%2E%2E', 'pro%3AINBOX%3A5%2Fetiquettes', 'pro%',
                        'pro%3a%ZZ', 'pro%C3'):
            statut, corps = requete(self.port, 'GET', '/api/messages/' + mauvais)
            # refusé par le ROUTEUR (`introuvable`), jamais transmis au service (`message_inconnu`)
            self.assertEqual((statut, json.loads(corps)['erreur']), (404, 'introuvable'), mauvais)

    def test_routes_servies(self):
        for chemin in ('/api/journal?limite=5', '/api/reglages', '/api/boites',
                       '/api/messages?boite=pro&dossier=INBOX&tri=objet_asc&limite=2&decalage=2'):
            self.assertEqual(requete(self.port, 'GET', chemin)[0], 200, chemin)
        self.assertEqual(requete(self.port, 'POST', '/api/reglages', {'theme': 'clair'})[0], 403)   # sans jeton
        self.assertEqual(requete(self.port, 'POST', '/api/reglages', {'theme': 'clair'}, self.jeton)[0], 200)
        self.assertEqual(requete(self.port, 'POST', '/api/groupe/apercu', {'messages': ['x'], 'action': 'marquer_lu'})[0],
                         403)


if __name__ == '__main__':
    unittest.main()
