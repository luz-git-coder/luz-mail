# SPDX-License-Identifier: MIT
"""Relève qui ne perd aucun message et dit quand elle est incomplète ; annulation qui ne défait que ce que le tri a
fait ; proposition acceptée selon son résultat ; règle de l'assistant non activée hors d'une passe applicable."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mail import services as module_services
from mail.connecteur import ErreurConnecteur, MessageBrut
from mail.connecteurs.factice import Factice
from mail.services import Services
from socle.http_local import ErreurHTTP


class Horloge:
    def __init__(self):
        self.t = datetime(2026, 12, 7, 18, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.t


def msg(uid, dossier='INBOX', lu=False, objet=None, expediteur='a@exemple.invalid'):
    return MessageBrut(uid=uid, dossier=dossier, expediteur=expediteur, message_id='<m%d@exemple.invalid>' % uid,
                       objet=objet or 'Objet %d' % uid, texte='t', lu=lu)


def regle(nom, *actions, objet='x'):
    return {'format': 1, 'nom': nom, 'si': {'champ': 'objet', 'op': 'contient', 'valeur': objet}, 'alors': list(actions)}


class Banc(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.h = Horloge()
        self.ouverts = []

    def tearDown(self):
        for s in self.ouverts:
            s.fermer()
        self.tmp.cleanup()

    def services(self, messages):
        self.conn = Factice(messages)
        d = Path(self.tmp.name) / str(len(self.ouverts))
        d.mkdir()
        s = Services(str(d / 'base.sqlite'), str(d / 'journal'),
                     boites=[('essai', 'Essai', 'moi@exemple.invalid', self.conn)], horloge=self.h)
        self.ouverts.append(s)
        return s

    def dernier_uid(self, s, dossier='INBOX'):
        return s.cx.execute("SELECT dernier_uid FROM dossier WHERE boite_id = 'essai' AND nom = ?", (dossier,)).fetchone()[0]

    def boite(self, s):
        return s.boites({})['boites'][0]

    def evenements(self, s, nom):
        return [json.loads(l[0]) for l in s.cx.execute('SELECT details FROM journal_action WHERE evenement = ?', (nom,))]

    def appliquer(self, s, plan, **extra):
        return s.tri_appliquer(dict({'jeton': plan['jeton'], 'empreinte': plan['empreinte']}, **extra), id=plan['passe'])

    def annuler(self, s, passe):
        return s.tri_annuler({'jeton': s.tri_apercu_annulation({}, id=passe)['jeton']}, id=passe)

    def groupe(self, s, ids, action, **p):
        return self.appliquer(s, s.groupe_apercu(dict({'messages': ids, 'action': action}, **p)))

    def regles_actives(self, s, *definitions):
        ids = []
        for n, d in enumerate(definitions, 1):
            ids.append(s.ajouter_regle(d, ordre=n * 10))
            s.regle_activer({'actif': True}, id=ids[-1])
        return ids


class TestReleve(Banc):
    def test_message_illisible_redemande_a_la_releve_suivante(self):
        s = self.services([msg(1, expediteur='illisible'), msg(2)])
        r = s.releve({})
        self.assertEqual((r['nouveaux'], [e.get('uid') for e in r['erreurs']]), (1, [1]))
        self.assertEqual(self.dernier_uid(s), 0)
        self.conn._boite[('INBOX', 1)] = msg(1)
        r = s.releve({})
        self.assertEqual((r['nouveaux'], r['erreurs']), (1, []))
        self.assertEqual(s.cx.execute('SELECT count(*) FROM message').fetchone()[0], 2)
        self.assertEqual(self.dernier_uid(s), 2)

    def test_message_toujours_illisible_compte_puis_laisse(self):
        s = self.services([msg(1, expediteur='illisible'), msg(2)])
        for _ in range(module_services.ESSAIS_ILLISIBLE):
            r = s.releve({})
        self.assertEqual(self.dernier_uid(s), 2)
        self.assertEqual((r['illisibles'], self.boite(s)['illisibles']), (1, 1))
        r = s.releve({})
        self.assertEqual((r['erreurs'], r['illisibles']), ([], 1))

    def test_dossier_en_echec_releve_partielle_date_complete_gardee(self):
        s = self.services([msg(1), msg(2, dossier='Autre')])
        lire = self.conn.relever
        panne = {'Autre'}

        def relever(dossier, depuis, contexte):
            if dossier in panne:
                raise ErreurConnecteur('refus')
            return lire(dossier, depuis, contexte)
        self.conn.relever = relever
        s.releve({})
        b = self.boite(s)
        self.assertEqual((b['etat'], b['motif'], b['derniere_releve']), ('pret', 'releve_partielle', None))
        panne.clear()
        s.releve({})
        b = self.boite(s)
        complete = b['derniere_releve']
        self.assertEqual((b['motif'], complete is not None), (None, True))
        panne.add('Autre')
        self.h.t += timedelta(minutes=5)
        s.releve({})
        b = self.boite(s)
        self.assertEqual((b['motif'], b['derniere_releve']), ('releve_partielle', complete))

    def test_limite_de_tours_releve_incomplete(self):
        ancien = module_services.TOURS_RELEVE_MAX
        module_services.TOURS_RELEVE_MAX = 1
        self.addCleanup(setattr, module_services, 'TOURS_RELEVE_MAX', ancien)
        s = self.services([msg(i) for i in range(1, module_services.RELEVE_MAX + 2)])
        r = s.releve({})
        self.assertEqual([(e.get('dossier'), e.get('motif')) for e in r['erreurs']], [('INBOX', 'releve_incomplete')])
        self.assertIn('relancez', r['erreurs'][0]['detail'])
        self.assertEqual(self.boite(s)['motif'], 'releve_incomplete')
        r = s.releve({})
        self.assertEqual((r['nouveaux'], r['erreurs'], self.boite(s)['motif']), (1, [], None))

    def test_lu_change_ailleurs_non_repris(self):
        """Limite écrite dans README : les drapeaux d'un message déjà relevé ne sont pas relus."""
        s = self.services([msg(1)])
        s.releve({})
        self.conn._boite[('INBOX', 1)] = msg(1, lu=True)
        s.releve({})
        self.assertFalse(s._vues()[0]['lu'])


class TestAnnulation(Banc):
    def test_operation_sans_effet_pas_inversee(self):
        s = self.services([msg(1, lu=True, objet='x')])
        s.releve({})
        ids = self.regles_actives(s, regle('a', {'action': 'marquer_non_lu'}), regle('b', {'action': 'marquer_lu'}))
        plan = s.tri_apercu({'regles': ids})
        self.assertEqual([o['action'] for o in plan['operations']], ['marquer_non_lu', 'marquer_lu'])
        r = self.appliquer(s, plan, decochees=[1])
        self.assertEqual((r['appliquees'], r['sans_effet']), (0, 1))
        r = self.annuler(s, plan['passe'])
        self.assertEqual(r['annulees'], 0)
        self.assertTrue(s._vues()[0]['lu'])
        self.assertEqual(self.conn.operations, [])

    def test_etiquette_reposee_par_l_utilisateur_reste(self):
        s = self.services([msg(1, objet='x')])
        s.releve({})
        ids = self.regles_actives(s, regle('a', {'action': 'etiqueter', 'etiquette': 'Suivi'}))
        plan = s.tri_apercu({'regles': ids})
        self.appliquer(s, plan)
        mid = s._vues()[0]['id']
        self.h.t += timedelta(minutes=1)
        s.message_etiqueter({'etiquette': 'Suivi', 'retirer': True}, id=mid)
        s.message_etiqueter({'etiquette': 'Suivi'}, id=mid)
        r = self.annuler(s, plan['passe'])
        self.assertEqual(([c['motif'] for c in r['conflits']], s._vues()[0]['etiquettes']), (['etat_change'], ['Suivi']))

    def test_etiquette_de_la_regle_retiree_a_l_annulation(self):
        s = self.services([msg(1, objet='x')])
        s.releve({})
        ids = self.regles_actives(s, regle('a', {'action': 'etiqueter', 'etiquette': 'Suivi'}))
        plan = s.tri_apercu({'regles': ids})
        self.appliquer(s, plan)
        self.h.t += timedelta(minutes=1)
        r = self.annuler(s, plan['passe'])
        self.assertEqual((r['annulees'], r['conflits'], s._vues()[0]['etiquettes']), (1, [], []))

    def test_archive_deplace_depuis_conflit(self):
        s = self.services([msg(1)])
        s.releve({})
        mid = s._vues()[0]['id']
        r = self.groupe(s, [mid], 'archiver')
        s.cx.execute("UPDATE message SET dossier = 'Classement' WHERE id = ?", (mid,))
        r = self.annuler(s, r['passe'])
        self.assertEqual([c['motif'] for c in r['conflits']], ['etat_change'])
        self.assertEqual(s._vue(mid)['dossier'], 'Classement')

    def test_brouillon_d_une_autre_passe_garde(self):
        s = self.services([msg(1, objet='x')])
        s.releve({})
        ids = self.regles_actives(s, regle('a', {'action': 'preparer_brouillon', 'modele': 'Merci.'}))
        p1 = s.tri_apercu({'regles': ids})
        self.appliquer(s, p1)
        b1 = s.brouillons({})['brouillons'][0]['id']
        s.brouillon_abandonner({}, id=b1)
        p2 = s.tri_apercu({'regles': ids})
        self.appliquer(s, p2)
        b2 = [b['id'] for b in s.brouillons({})['brouillons']]
        self.assertEqual(len(b2), 1)
        self.annuler(s, p1['passe'])
        self.assertEqual([b['id'] for b in s.brouillons({})['brouillons']], b2)
        self.annuler(s, p2['passe'])
        self.assertEqual(s.brouillons({})['brouillons'], [])

    def test_annulation_en_partie_puis_reprise(self):
        s = self.services([msg(1), msg(2)])
        s.releve({})
        ids = sorted(v['id'] for v in s._vues())
        r = self.groupe(s, ids, 'marquer_lu')
        passe = r['passe']
        s.cx.execute('UPDATE message SET lu = 0 WHERE id = ?', (ids[1],))
        r = self.annuler(s, passe)
        self.assertEqual((r['annulees'], len(r['conflits']), r['restantes']), (1, 1, 1))
        self.assertEqual(s._passe(passe)['etat'], 'appliquee')
        self.assertEqual(self.evenements(s, 'tri_annule_en_partie')[0]['restantes'], 1)
        replie = s.journal_lire({'regrouper': '1', 'passe': passe, 'phase': 'annulation'})['entrees']
        self.assertEqual(len(replie), 2)
        s.cx.execute('UPDATE message SET lu = 1 WHERE id = ?', (ids[1],))
        r = self.annuler(s, passe)
        self.assertEqual((r['annulees'], r['conflits'], r['restantes']), (1, [], 0))
        self.assertEqual(s._passe(passe)['etat'], 'annulee')
        self.assertEqual([v['lu'] for v in s._vues()], [False, False])


class TestPetitsDefauts(Banc):
    def proposition(self, s, operations):
        s.cx.execute("INSERT INTO proposition_ia (id, nature, contenu, cree_le) VALUES ('p1', 'classement', ?, '2026-12-07')",
                     (json.dumps({'operations': operations}),))
        return s.assistant_accepter({}, id='p1')

    def test_proposition_sans_operation_appliquee_pas_acceptee(self):
        s = self.services([msg(1)])
        s.releve({})
        mid = s._vues()[0]['id']
        a = self.proposition(s, [{'message_id': mid, 'action': 'marquer_lu'}])
        r = self.appliquer(s, a, decochees=[1])
        self.assertEqual(r['appliquees'], 0)
        self.assertEqual(s.cx.execute("SELECT statut FROM proposition_ia WHERE id = 'p1'").fetchone()[0], 'proposee')
        self.assertEqual(self.evenements(s, 'assistant_proposition_acceptee'), [])
        self.assertEqual(self.evenements(s, 'assistant_proposition_sans_effet')[0]['appliquees'], 0)

    def test_proposition_appliquee_acceptee(self):
        s = self.services([msg(1)])
        s.releve({})
        a = self.proposition(s, [{'message_id': s._vues()[0]['id'], 'action': 'marquer_lu'}])
        self.assertEqual(self.appliquer(s, a)['appliquees'], 1)
        self.assertEqual(s.cx.execute("SELECT statut FROM proposition_ia WHERE id = 'p1'").fetchone()[0], 'acceptee')

    def test_origine_suggestion_sans_json1(self):
        s = self.services([msg(1)])
        s.releve({})
        v = s._vues()[0]
        s.cx.execute("INSERT INTO passe_tri (id, regles, empreinte, etat, simulee_le) VALUES ('p', '[]', ?, 'appliquee', 't')", ('0' * 64,))
        s.cx.execute("INSERT INTO operation (id, passe_id, rang, message_id, regle_id, action, etat_avant, etat_apres, statut) "
                     "VALUES ('p-1', 'p', 1, ?, 'manuel', 'deplacer', ?, ?, 'appliquee')",
                     (v['id'], json.dumps({'dossier': 'INBOX'}), json.dumps({'dossier': module_services.regles.DOSSIER_SUGGESTIONS})))

        def absente(*_):
            raise RuntimeError('json_extract absente')
        s.cx.create_function('json_extract', 2, absente)
        self.assertEqual(s._origine_suggestion(v), 'INBOX')

    def test_base_d_avant_s_ouvre_et_garde_l_ancienne_annulation(self):
        s = self.services([msg(1, objet='x')])
        s.releve({})
        ids = self.regles_actives(s, regle('a', {'action': 'preparer_brouillon', 'modele': 'Merci.'}))
        p1 = s.tri_apercu({'regles': ids})
        self.appliquer(s, p1)
        chemin, journal = s.chemin_base, s.dossier_journal
        s.cx.execute('ALTER TABLE operation DROP COLUMN brouillon_id')
        s.cx.execute('DROP TABLE releve_echec')
        s.fermer()
        self.ouverts.remove(s)
        s = Services(chemin, journal, boites=[('essai', 'Essai', 'moi@exemple.invalid', self.conn)], horloge=self.h)
        self.ouverts.append(s)
        self.assertEqual(len(module_services.copies_avant_migration(chemin)), 1)
        self.assertIsNone(s.cx.execute('SELECT brouillon_id FROM operation').fetchone()[0])
        self.assertEqual(s.releve({})['illisibles'], 0)
        self.annuler(s, p1['passe'])
        self.assertEqual(s.brouillons({})['brouillons'], [])

    def test_regle_de_l_assistant_non_activee_hors_passe_applicable(self):
        s = self.services([msg(1, objet='x')])
        s.releve({})
        ia = s.ajouter_regle(regle('ia', {'action': 'marquer_lu'}), auteur='ia')
        with self.assertRaises(ErreurHTTP) as e:
            s.tri_apercu({'regles': [ia]})
        self.assertEqual((e.exception.statut, e.exception.code), (409, 'regle_non_activee'))
        self.assertEqual(len(s.tri_simuler({'regles': [ia]})['operations']), 1)
        essai = s.ajouter_regle(regle('essai', {'action': 'marquer_lu'}))
        self.assertIsNotNone(s.tri_apercu({'regles': [essai]})['passe'])


if __name__ == '__main__':
    unittest.main()
