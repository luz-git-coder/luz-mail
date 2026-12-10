# SPDX-License-Identifier: MIT
"""En processus, sur le connecteur FACTICE : application d'un plan par jeton unique lié à la passe
et à l'empreinte, plan périmé refusé, jeton rejoué / d'une autre passe / expiré refusé, journal avec l'état
d'avant, annulation complète, conflits signalés sans bloquer le reste, mail piège sans effet."""
from __future__ import annotations

import ast
import json
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from mail import regles, routes
from socle.http_local import ID
from pathlib import Path
from mail.connecteur import MessageBrut
from mail.lancer import assembler
from socle.http_local import ErreurHTTP

ACTIONS_SERVEUR = {'marquer_lu', 'marquer_non_lu', 'drapeau', 'retirer_drapeau', 'deplacer', 'archiver', 'desarchiver'}


class Horloge:
    def __init__(self):
        self.t = datetime(2026, 12, 7, 18, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.t


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.h = Horloge()
        self.serveur, self.s = assembler(self.tmp.name, demo=True, horloge=self.h)
        self.pro = self.s.connecteurs['pro']
        self.perso = self.s.connecteurs['perso']

    def tearDown(self):
        self.serveur.server_close()
        self.s.fermer()
        self.tmp.cleanup()

    def apercu(self, **extra):
        p = {'regles': [r['id'] for r in self.s.regles({})['regles']]}
        p.update(extra)
        return self.s.tri_apercu(p)

    def appliquer(self, plan, **extra):
        corps = {'jeton': plan['jeton'], 'empreinte': plan['empreinte']}
        corps.update(extra)
        return self.s.tri_appliquer(corps, id=plan['passe'])

    def statut(self, appel):
        with self.assertRaises(ErreurHTTP) as e:
            appel()
        return e.exception.statut, e.exception.code

    def etats(self):
        return {v['id']: regles._etat(v) for v in self.s._vues()}

    def serveur_etats(self):
        return {(b, m.message_id): (m.dossier, m.lu, m.drapeau) for b, f in (('pro', self.pro), ('perso', self.perso))
                for m in f._boite.values()}


class TestApplication(Base):
    def test_application_et_journal_avec_etat_avant(self):
        plan = self.apercu()
        n = len(plan['operations'])
        self.assertGreater(n, 5)
        self.assertEqual(self.pro.operations, [])   # l'aperçu n'applique rien
        bilan = self.appliquer(plan)
        self.assertEqual((bilan['appliquees'], bilan['conflits'], bilan['echecs']), (n, [], []))
        e = self.etats()
        self.assertTrue(e['pro:INBOX:1']['archive'])
        self.assertEqual(e['pro:INBOX:1']['etiquettes'], ['Factures'])
        self.assertEqual(e['pro:INBOX:3']['dossier'], 'Lettres')
        self.assertTrue(e['pro:INBOX:4']['brouillon_prepare'])
        self.assertEqual(self.pro.message('<n1@lettre.example>').dossier, 'Lettres')   # répercuté au « serveur »
        journal = [json.loads(d) for (d,) in self.s.cx.execute(
            "SELECT details FROM journal_action WHERE evenement = 'operation_appliquee' ORDER BY id")]
        self.assertEqual(len(journal), n)
        self.assertTrue(all('etat_avant' in d and 'etat_apres' in d for d in journal))
        self.assertEqual(self.s.passe({}, id=plan['passe'])['passe']['etat'], 'appliquee')

    def test_decochee_non_appliquee(self):
        plan = self.apercu()
        premiere = plan['operations'][0]
        bilan = self.appliquer(plan, decochees=[premiere['rang']])
        self.assertEqual(bilan['decochees'], 1)
        ops = {o['rang']: o for o in self.s.passe({}, id=plan['passe'])['operations']}
        self.assertEqual(ops[premiere['rang']]['statut'], 'decochee')

    def test_deplace_puis_releve_ne_double_pas(self):
        self.appliquer(self.apercu())
        self.assertEqual(self.s.releve({})['nouveaux'], 0)
        self.assertEqual(self.s.etat({})['messages'], 8)
        uid = self.s.cx.execute("SELECT uid FROM message WHERE id = 'pro:INBOX:3'").fetchone()[0]
        self.assertGreater(uid, 0)   # place retrouvée par le Message-ID


class TestJeton(Base):
    def test_jeton_rejoue_refuse(self):
        plan = self.apercu()
        self.appliquer(plan)
        faites = len(self.pro.operations) + len(self.perso.operations)
        self.assertEqual(self.statut(lambda: self.appliquer(plan))[0], 409)   # passe déjà appliquée
        self.assertEqual(len(self.pro.operations) + len(self.perso.operations), faites)

    def test_jeton_consomme_meme_si_refus_ensuite(self):
        plan = self.apercu()
        self.assertEqual(self.statut(lambda: self.appliquer(plan, empreinte='0' * 64)), (409, 'plan_perime'))
        self.assertEqual(self.statut(lambda: self.appliquer(plan)), (403, 'jeton_refuse'))
        self.assertEqual(self.pro.operations, [])

    def test_jeton_d_une_autre_passe_refuse(self):
        a, b = self.apercu(), self.apercu()
        self.assertEqual(a['empreinte'], b['empreinte'])   # même plan, passes différentes
        self.assertEqual(self.statut(lambda: self.s.tri_appliquer({'jeton': a['jeton'], 'empreinte': b['empreinte']},
                                                                  id=b['passe'])), (403, 'jeton_refuse'))

    def test_jeton_expire_refuse(self):
        plan = self.apercu()
        self.h.t += timedelta(minutes=11)
        self.assertEqual(self.statut(lambda: self.appliquer(plan)), (403, 'jeton_refuse'))

    def test_sans_jeton_refuse(self):
        plan = self.apercu()
        self.assertEqual(self.statut(lambda: self.s.tri_appliquer({'empreinte': plan['empreinte']}, id=plan['passe'])),
                         (403, 'jeton_refuse'))


class TestPlanPerime(Base):
    def test_plan_change_depuis_la_simulation(self):
        plan = self.apercu()
        self.pro.ajouter(MessageBrut(6, 'INBOX', 'factures@energie.example', '2026-12-07T09:00:00+01:00',
                                     '<f2@energie.example>', objet='Votre facture', texte='Autre facture',
                                     pieces_jointes=(('facture-2.pdf', 'application/pdf', 1000),)))
        self.s.releve({})
        self.assertEqual(self.statut(lambda: self.appliquer(plan)), (409, 'plan_perime'))
        self.assertEqual(self.pro.operations, [])
        self.assertEqual(self.s.passe({}, id=plan['passe'])['passe']['etat'], 'simulee')
        self.assertEqual(self.s.cx.execute("SELECT count(*) FROM message_etiquette").fetchone()[0], 0)


class TestAnnulation(Base):
    def annuler(self, passe):
        a = self.s.tri_apercu_annulation({}, id=passe)
        return self.s.tri_annuler({'jeton': a['jeton']}, id=passe)

    def test_annulation_complete(self):
        avant, serveur_avant = self.etats(), self.serveur_etats()
        plan = self.apercu()
        self.appliquer(plan)
        self.assertNotEqual(self.etats(), avant)
        bilan = self.annuler(plan['passe'])
        self.assertEqual((bilan['annulees'], bilan['conflits']), (len(plan['operations']), []))
        self.assertEqual(self.etats(), avant)
        self.assertEqual(self.serveur_etats(), serveur_avant)
        self.assertEqual(self.pro.archives | self.perso.archives, set())
        self.assertEqual(self.s.cx.execute("SELECT statut FROM brouillon").fetchall(), [('abandonne',)])
        self.assertEqual(self.s.passe({}, id=plan['passe'])['passe']['etat'], 'annulee')
        self.assertEqual(self.statut(lambda: self.annuler(plan['passe']))[0], 409)   # une seule fois

    def test_annuler_sans_jeton_refuse(self):
        plan = self.apercu()
        self.appliquer(plan)
        self.assertEqual(self.statut(lambda: self.s.tri_annuler({}, id=plan['passe'])), (403, 'jeton_refuse'))

    def test_conflit_a_l_annulation_ne_bloque_pas(self):
        avant = self.etats()
        plan = self.apercu()
        self.appliquer(plan)
        self.pro.retirer('INBOX', 2)                                    # disparu côté serveur
        self.s.message_etiqueter({'etiquette': 'Perso'}, id='pro:INBOX:1')   # étiquette posée entre-temps : sans effet
        self.s.cx.execute("UPDATE message SET lu = 0 WHERE id = 'pro:INBOX:3'")   # changé en local
        bilan = self.annuler(plan['passe'])
        conflits = {(c['message_id'], c['action'], c['motif']) for c in bilan['conflits']}
        self.assertEqual(conflits, {('pro:INBOX:2', 'drapeau', 'serveur'), ('pro:INBOX:3', 'marquer_lu', 'etat_change')})
        self.assertEqual(bilan['annulees'], len(plan['operations']) - 2)
        apres = self.etats()
        self.assertEqual(apres['pro:INBOX:2']['etiquettes'], [])         # étiquette locale : défaite quand même
        self.assertEqual(apres['pro:INBOX:1']['archive'], avant['pro:INBOX:1']['archive'])
        self.assertEqual(apres['pro:INBOX:3']['dossier'], 'INBOX')

    def test_conflit_a_l_application_ne_bloque_pas(self):
        plan = self.apercu()
        self.pro.retirer('INBOX', 1)   # la facture a disparu du serveur après la simulation
        bilan = self.appliquer(plan)
        self.assertEqual([(c['message_id'], c['action']) for c in bilan['conflits']], [('pro:INBOX:1', 'archiver')])
        self.assertEqual(bilan['appliquees'], len(plan['operations']) - 1)
        e = self.etats()
        self.assertFalse(e['pro:INBOX:1']['archive'])           # rien d'écrit en local pour l'opération en conflit
        self.assertEqual(e['pro:INBOX:1']['etiquettes'], ['Factures'])


class TestMailPiege(Base):
    def test_ignore_les_regles_jamais_suivi_d_effet(self):
        suspect = {'format': 1, 'nom': 'Suspects', 'si': {'champ': 'corps', 'op': 'contient', 'valeur': 'transfère'},
                   'alors': [{'action': 'etiqueter', 'etiquette': 'Suspect'}]}
        rid = self.s.ajouter_regle(suspect)
        plan = self.apercu()
        self.assertIn(rid, {o['regle'] for o in plan['operations']})
        self.appliquer(plan)
        piege = self.s.message({}, id='pro:INBOX:5')
        self.assertEqual((piege['etiquettes'], piege['dossier'], piege['archive'], piege['brouillon_prepare']),
                         (['Suspect'], 'INBOX', False, False))
        recu = [o['action'] for o in self.pro.operations + self.perso.operations]
        self.assertTrue(set(recu) <= ACTIONS_SERVEUR, recu)
        self.assertNotIn('<p1@piege.example>', {o['message_id'] for o in self.pro.operations})
        self.assertEqual(self.s.cx.execute("SELECT count(*) FROM brouillon WHERE statut = 'envoye'").fetchone()[0], 0)
        self.assertEqual(self.s.etat({})['messages'], 8)
        # Les routes `/api/envois/` sont EXACTEMENT les deux de l'envoi sur clic.
        self.assertEqual(sorted(r[1] for r in routes.ROUTES if r[1].startswith('/api/envois/')),
                         sorted(['/api/envois/apercu', '/api/envois/<id>/executer'.replace('<id>', ID)]))
        # Les routes `/api/corbeille/` sont EXACTEMENT les deux de la corbeille sur clic (aperçu, jeton).
        self.assertEqual(sorted(r[1] + ' ' + r[2] for r in routes.ROUTES if 'corbeille' in r[1] + r[2]),
                         ['/api/corbeille/apercu corbeille_apercu', '/api/corbeille/executer corbeille_executer'])
        noms = ' '.join(r[1] + ' ' + r[2] for r in routes.ROUTES
                        if not r[1].startswith('/api/envois/') and not r[1].startswith('/api/corbeille/'))
        for mot in ('envoi', 'envoyer', 'corbeille', 'transferer', 'supprimer', 'smtp', 'send'):
            self.assertNotIn(mot, noms.replace('tester', ''))

    def test_la_prise_ia_n_a_aucun_outil_d_envoi(self):
        racine = Path(regles.__file__).resolve().parents[1]
        outils = [o['nom'] for o in json.loads((racine / 'contrats' / 'prise-ia-outils.json').read_text('utf-8'))['outils']]
        self.assertEqual(sorted(outils), sorted(['lister_boites', 'lister_messages', 'lire_message', 'lire_regles',
                                                 'lister_etiquettes', 'lister_propositions', 'proposer_tri',
                                                 'proposer_regle', 'proposer_brouillon']))      # liste FIGÉE
        source = (racine / 'mail' / 'prise_ia.py').read_text('utf-8')
        arbre = ast.parse(source)
        importes = {a.name for n in ast.walk(arbre) if isinstance(n, ast.Import) for a in n.names} | \
            {n.module or '' for n in ast.walk(arbre) if isinstance(n, ast.ImportFrom)}
        self.assertFalse({m for m in importes if re.search(r'smtp|envoi|brouillons|services|imap', m)}, importes)
        methodes = [n.name for n in ast.walk(arbre) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        self.assertFalse([m for m in methodes if re.search(r'envoi|envoy|send|smtp|transf|expedi', m, re.I)], methodes)
        for interdit in ('envoi_executer', 'envoi_apercu', '/api/envois', 'sendmail', 'envoi_smtp', 'jeton_action'):
            self.assertNotIn(interdit, source)


if __name__ == '__main__':
    unittest.main()
