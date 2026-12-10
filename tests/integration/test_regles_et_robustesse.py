# SPDX-License-Identifier: MIT
"""Routes des règles (créer, modifier, activer, désactiver, retirer) et robustesse de
l'application face à une exception quelconque d'un connecteur (OSError…), sur des boîtes FACTICES (aucun réseau)."""
from __future__ import annotations

import ast
import json
import os
import re
import signal
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from socle.http_local import ID
from mail import routes
from mail.connecteur import MessageBrut
from mail.connecteurs.factice import Factice
from mail.services import Services
from socle.http_local import ErreurHTTP
from tests.lanceur.test_serveur import demarrer, requete
from tests.session_http import ECRITURE

REGLE = {'format': 1, 'nom': 'Lire les lettres', 'si': {'champ': 'objet', 'op': 'contient', 'valeur': 'Lettre'},
         'alors': [{'action': 'marquer_lu'}]}


def brut(uid, objet, message_id=True):
    return MessageBrut(uid=uid, dossier='INBOX', expediteur='a%d@exemple.invalid' % uid, objet=objet,
                       date_envoi='2026-12-07T10:%02d:00+01:00' % uid,
                       message_id='<r%d@exemple.invalid>' % uid if message_id else None)


class Panne(Factice):
    """Factice qui lève une exception HORS contrat (OSError) à la n-ième opération."""
    def __init__(self, messages, panne_a=2, exc=OSError):
        super().__init__(messages)
        self.appels, self.panne_a, self.exc = 0, panne_a, exc

    def appliquer(self, operation, contexte):
        self.appels += 1
        if self.appels == self.panne_a:
            raise self.exc('connexion perdue (fictif)')
        return super().appliquer(operation, contexte)


class SansUid(Factice):
    """Factice qui déplace sans rendre le nouvel UID (comme un serveur IMAP sans UIDPLUS)."""
    def appliquer(self, operation, contexte):
        place = super().appliquer(operation, contexte)
        return dict(place, uid=None) if place else place


class Base(unittest.TestCase):
    def services(self, connecteur):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        s = Services(Path(self.tmp.name, 'b.sqlite'), Path(self.tmp.name, 'journal'),
                     [('pro', 'Pro', 'moi@exemple.invalid', connecteur)])
        self.addCleanup(s.fermer)
        s.releve({})
        return s

    def appliquer(self, s, *definitions):
        plan = s.tri_apercu({'definitions': list(definitions)})
        return plan, s.tri_appliquer({'jeton': plan['jeton'], 'empreinte': plan['empreinte']}, id=plan['passe'])

    def erreur(self, appel):
        with self.assertRaises(ErreurHTTP) as e:
            appel()
        return e.exception.statut, e.exception.code


class TestRobustesse(Base):
    def test_oserror_rattrapee_passe_appliquee_puis_annulee(self):
        c = Panne([brut(i, 'Lettre %d' % i) for i in (1, 2, 3)])
        s = self.services(c)
        plan, bilan = self.appliquer(s, REGLE)
        self.assertEqual((bilan['appliquees'], len(bilan['echecs']), len(bilan['a_rapprocher'])), (2, 0, 1))
        self.assertEqual(bilan['a_rapprocher'][0]['motif'], 'a_rapprocher')       # réponse perdue : résultat inconnu
        self.assertEqual(s._passe(plan['passe'])['etat'], 'appliquee')
        self.assertEqual(sum(v['lu'] for v in s._vues()), 2)               # l'opération en panne est revenue en arrière
        a = s.tri_apercu_annulation({}, id=plan['passe'])
        r = s.tri_annuler({'jeton': a['jeton']}, id=plan['passe'])
        self.assertEqual((r['annulees'], r['conflits']), (2, []))
        self.assertEqual(sum(v['lu'] for v in s._vues()), 0)
        self.assertEqual(s._passe(plan['passe'])['etat'], 'annulee')
        evenements = [l[0] for l in s.cx.execute('SELECT evenement FROM journal_action')]
        self.assertIn('operation_a_rapprocher', evenements)
        self.assertIn('tri_applique', evenements)

    def test_panne_pendant_l_annulation_est_un_conflit(self):
        c = Panne([brut(i, 'Lettre %d' % i) for i in (1, 2)], panne_a=99)
        s = self.services(c)
        plan, _b = self.appliquer(s, REGLE)
        c.appels, c.panne_a = 0, 1
        a = s.tri_apercu_annulation({}, id=plan['passe'])
        r = s.tri_annuler({'jeton': a['jeton']}, id=plan['passe'])
        self.assertEqual((r['annulees'], len(r['conflits']), len(r['a_rapprocher'])), (1, 0, 1))
        self.assertEqual((r['restantes'], s._passe(plan['passe'])['etat']), (1, 'appliquee'))

    def test_interruption_hors_connecteur_passe_reprenable(self):
        s = self.services(Factice([brut(i, 'Lettre %d' % i) for i in (1, 2, 3)]))
        vrai_appliquer, vrai_annuler = Services._appliquer_une, Services._annuler_une
        compte = {'n': 0}

        def casse(vrai):
            def f(*a):
                compte['n'] += 1
                if compte['n'] == 2:
                    raise RuntimeError('panne locale (fictive)')
                return vrai(s, *a)
            return f
        plan = s.tri_apercu({'definitions': [REGLE]})
        with mock.patch.object(s, '_appliquer_une', side_effect=casse(vrai_appliquer)):
            with self.assertRaises(RuntimeError):
                s.tri_appliquer({'jeton': plan['jeton'], 'empreinte': plan['empreinte']}, id=plan['passe'])
        self.assertEqual(s._passe(plan['passe'])['etat'], 'appliquee')            # annulable malgré la panne
        compte['n'] = 1                                                          # panne dès la 1re
        a = s.tri_apercu_annulation({}, id=plan['passe'])
        with mock.patch.object(s, '_annuler_une', side_effect=casse(vrai_annuler)):
            with self.assertRaises(RuntimeError):
                s.tri_annuler({'jeton': a['jeton']}, id=plan['passe'])
        self.assertEqual(s._passe(plan['passe'])['etat'], 'appliquee')            # reprise possible
        ev = [l[0] for l in s.cx.execute('SELECT evenement FROM journal_action')]
        self.assertIn('tri_interrompu', ev)
        self.assertIn('annulation_interrompue', ev)

    def test_jeton_consomme_puis_refus_ecrit_au_journal(self):
        s = self.services(Factice([brut(1, 'Lettre')]))
        plan = s.tri_apercu({'definitions': [REGLE]})
        self.assertEqual(self.erreur(lambda: s.tri_appliquer({'jeton': plan['jeton'], 'empreinte': '0' * 64},
                                                             id=plan['passe'])), (409, 'plan_perime'))
        details = [json.loads(l[0]) for l in s.cx.execute(
            "SELECT details FROM journal_action WHERE evenement = 'tri_refuse_plan_perime'")]
        self.assertEqual(details, [{'motif': 'empreinte_envoyee', 'passe': plan['passe']}])

    def test_sans_message_id_deplace_sans_uid_pas_double(self):
        s = self.services(SansUid([brut(1, 'Lettre', message_id=False), brut(2, 'Autre', message_id=False)]))
        _p, bilan = self.appliquer(s, dict(REGLE, alors=[{'action': 'deplacer', 'dossier': 'Classe'}]))
        self.assertEqual(bilan['appliquees'], 1)
        self.assertLess(s._vues(" WHERE m.objet = 'Lettre'")[0]['_uid'], 0)
        self.assertEqual(s.releve({})['nouveaux'], 0)
        self.assertEqual(s.etat({})['messages'], 2)
        v = s._vues(" WHERE m.objet = 'Lettre'")[0]
        self.assertEqual((v['dossier'], v['_uid'], v['id']), ('Classe', 1, 'pro:INBOX:1'))

    def test_deplacement_factice_rend_l_uid(self):
        s = self.services(Factice([brut(1, 'Lettre')]))
        self.appliquer(s, dict(REGLE, alors=[{'action': 'deplacer', 'dossier': 'Classe'}]))
        v = s._vues()[0]
        self.assertEqual((v['dossier'], v['_uid']), ('Classe', 1))      # connu tout de suite, sans relève


class TestRegles(Base):
    def test_creer_inactive_modifier_activer_desactiver_retirer(self):
        s = self.services(Factice([brut(1, 'Lettre')]))
        r = s.regle_creer({'definition': REGLE, 'ordre': 5})['regle']
        self.assertEqual((r['statut'], r['auteur'], r['ordre']), ('inactive', 'utilisateur', 5))
        self.assertEqual(self.erreur(lambda: s.tri_simuler({})), (422, 'aucune_regle'))   # inactive : pas suivie
        self.assertEqual(s.regle_activer({'actif': True}, id=r['id'])['regle']['statut'], 'active')
        self.assertEqual(len(s.tri_simuler({})['operations']), 1)
        m = s.regle_modifier({'ordre': 7}, id=r['id'])['regle']
        self.assertEqual((m['statut'], m['ordre']), ('active', 7))         # l'ordre seul ne désactive pas
        m = s.regle_modifier({'definition': dict(REGLE, nom='Autre nom')}, id=r['id'])['regle']
        self.assertEqual((m['statut'], m['nom']), ('inactive', 'Autre nom'))
        self.assertIsNone(s.cx.execute('SELECT activee_par FROM regle WHERE id = ?', (r['id'],)).fetchone()[0])
        s.regle_activer({'actif': True}, id=r['id'])
        self.assertEqual(s.regle_activer({'actif': False}, id=r['id'])['regle']['statut'], 'inactive')
        self.assertEqual(s.regle_retirer({}, id=r['id']), {'retiree': r['id']})
        self.assertEqual(s.regles({})['regles'], [])
        self.assertEqual(self.erreur(lambda: s.regle_retirer({}, id=r['id'])), (404, 'regle_inconnue'))
        ev = [l[0] for l in s.cx.execute('SELECT evenement FROM journal_action')]
        for e in ('regle_creee', 'regle_activee', 'regle_modifiee', 'regle_desactivee', 'regle_retiree'):
            self.assertIn(e, ev)

    def test_refus(self):
        s = self.services(Factice([brut(1, 'Lettre')]))
        self.assertEqual(self.erreur(lambda: s.regle_creer({'definition': dict(REGLE, format=2)})),
                         (422, 'regle_invalide'))
        self.assertEqual(self.erreur(lambda: s.regle_creer({'definition': REGLE, 'ordre': True})),
                         (422, 'ordre_invalide'))
        ident = s.regle_creer({'definition': REGLE})['regle']['id']
        self.assertEqual(self.erreur(lambda: s.regle_activer({'actif': 'oui'}, id=ident)), (422, 'actif_invalide'))
        self.assertEqual(self.erreur(lambda: s.regle_modifier({}, id=ident)), (422, 'rien_a_modifier'))
        self.assertEqual(self.erreur(lambda: s.regle_modifier({'definition': {'nom': 'x'}}, id=ident)),
                         (422, 'regle_invalide'))
        self.assertEqual(self.erreur(lambda: s.regle_activer({'actif': True}, id='r-inconnue')),
                         (404, 'regle_inconnue'))
        self.assertEqual(s.regles({})['regles'][0]['statut'], 'inactive')

    def test_routes_declarees_sans_mot_interdit(self):
        noms = {r[2] for r in routes.ROUTES}
        self.assertTrue({'regle_creer', 'regle_activer', 'regle_modifier', 'regle_retirer'} <= noms)
        # L'envoi existe par DEUX routes exactement (aperçu, exécution sur jeton).
        # Une route d'envoi se reconnaît à son CHEMIN, à son TRAITANT, et au code : un appel d'envoi SMTP n'existe
        # qu'à un seul endroit, `envoi_executer`, APRÈS la consommation d'un jeton `envoyer`.
        mots = re.compile(r'envoi|envoy|send|smtp|expedi|transf|repondre-auto|mailto', re.I)
        envois = sorted((r[1], r[2]) for r in routes.ROUTES if mots.search(r[1]) or mots.search(r[2]))
        self.assertEqual(envois, sorted([('/api/envois/apercu', 'envoi_apercu'),
                                         ('/api/envois/' + ID + '/executer', 'envoi_executer')]))
        self.assertEqual([r[2] for r in routes.ROUTES].count('envoi_executer'), 1)
        appels = {}                    # (attribut appelé) -> [(fichier, fonction englobante, ligne)]
        for f in sorted(Path(routes.__file__).parent.rglob('*.py')):
            arbre = ast.parse(f.read_text(encoding='utf-8'))
            for fn in [n for n in ast.walk(arbre) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
                for n in ast.walk(fn):
                    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                        appels.setdefault(n.func.attr, []).append((f.name, fn.name, n.lineno))
        quoi = lambda attr: sorted({(f, fn) for f, fn, _l in appels.get(attr, [])})
        self.assertEqual(quoi('sendmail'), [])
        for attr in ('mail', 'rcpt', 'docmd', 'send'):
            self.assertEqual(quoi(attr), [('envoi_smtp.py', 'envoyer')], attr)
        self.assertEqual(quoi('send_message'), [])
        self.assertEqual(quoi('envoyer'), [('brouillons.py', 'envoi_executer')])     # seul appelant de l'envoi SMTP
        self.assertEqual(quoi('envoi_executer'), [])                                  # jamais rappelé par un autre traitant
        ligne = lambda attr: min([l for f, fn, l in appels.get(attr, []) if fn == 'envoi_executer'], default=10 ** 9)
        self.assertLess(ligne('_consommer_jeton'), ligne('envoyer'))                  # pas d'envoi sans jeton consommé
        # L'absence de route corbeille est REMPLACÉE par une garantie
        # plus forte, sur le modèle de l'envoi : exactement deux routes, `connecteur.corbeille` appelé par
        # `corbeille_executer` SEUL, jamais rappelé par un autre traitant, et après la consommation du jeton.
        self.assertEqual(sorted(r[1] for r in routes.ROUTES if 'corbeille' in r[1]),
                         ['/api/corbeille/apercu', '/api/corbeille/executer'])
        self.assertEqual(quoi('corbeille'), [('corbeille.py', 'corbeille_executer')])
        self.assertEqual(quoi('corbeille_executer'), [])
        ligne_c = lambda attr: min([l for f, fn, l in appels.get(attr, []) if fn == 'corbeille_executer'], default=10 ** 9)
        self.assertLess(ligne_c('_consommer_jeton'), ligne_c('corbeille'))
        chemins = ' '.join(r[1] for r in routes.ROUTES if not r[1].startswith('/api/corbeille/'))
        for mot in ('envoyer', 'corbeille', 'transferer', 'supprimer', 'repondre-auto'):
            self.assertNotIn(mot, chemins)


@unittest.skipIf(os.name == 'nt', 'POSIX seulement (SIGTERM)')
class TestReglesHttp(unittest.TestCase):
    def test_jeton_exige_et_chaine(self):
        with tempfile.TemporaryDirectory() as d:
            proc, port = demarrer(d, demo=False)
            try:
                page = requete(port, 'GET', '/')[1]
                j = ECRITURE
                self.assertEqual(requete(port, 'POST', '/api/regles', {'definition': REGLE})[0], 403)
                statut, corps = requete(port, 'POST', '/api/regles', {'definition': REGLE}, j)
                self.assertEqual(statut, 200)
                r = json.loads(corps)['regle']
                self.assertEqual(r['statut'], 'inactive')
                base = '/api/regles/%s/' % r['id']
                self.assertEqual(requete(port, 'POST', base + 'activer', {'actif': True})[0], 403)
                self.assertEqual(json.loads(requete(port, 'POST', base + 'activer', {'actif': True}, j)[1])
                                 ['regle']['statut'], 'active')
                self.assertEqual(requete(port, 'POST', base + 'modifier', {'ordre': 3}, j)[0], 200)
                self.assertEqual(requete(port, 'POST', base + 'retirer', {}, j)[0], 200)
                self.assertEqual(json.loads(requete(port, 'GET', '/api/regles')[1])['regles'], [])
                self.assertEqual(requete(port, 'POST', '/api/regles', {'definition': {'nom': 'x'}}, j)[0], 422)
            finally:
                os.kill(proc.pid, signal.SIGTERM)
                self.assertEqual(proc.wait(timeout=10), 0)
                proc.stdout.close()
                proc.stderr.close()


if __name__ == '__main__':
    unittest.main()
