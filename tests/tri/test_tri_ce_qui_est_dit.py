# SPDX-License-Identifier: MIT
"""Relève avec un message illisible, aperçu hors corbeille par le nom, règle sur la taille, annulation en chaîne,
brouillon « à vérifier »."""
from __future__ import annotations

from datetime import timedelta

from mail import regles
from tests.tri.test_releve_et_annulation import Banc, msg, regle


class TestReleveIllisible(Banc):
    def test_message_illisible_releve_partielle(self):
        s = self.services([msg(1, expediteur='illisible'), msg(2)])
        r = s.releve({})
        self.assertEqual([(e.get('dossier'), e.get('motif')) for e in r['erreurs']], [('INBOX', 'message_illisible')])
        b = self.boite(s)
        self.assertEqual((b['etat'], b['motif'], b['derniere_releve']), ('pret', 'releve_partielle', None))
        self.conn._boite[('INBOX', 1)] = msg(1)
        s.releve({})
        b = self.boite(s)
        self.assertEqual(b['motif'], None)
        self.assertIsNotNone(b['derniere_releve'])


class TestApercuHorsCorbeille(Banc):
    def test_dossier_au_nom_d_indesirables_jamais_trie(self):
        s = self.services([msg(1, dossier='Spam', objet='x'), msg(2, objet='x')])
        s.releve({})
        s.cx.execute("UPDATE dossier SET role = 'autre' WHERE nom = 'Spam'")
        ids = self.regles_actives(s, regle('a', {'action': 'marquer_lu'}))
        plan = s.tri_apercu({'regles': ids})
        dossiers = [s._vue(o['message_id'])['dossier'] for o in plan['operations']]
        self.assertEqual(dossiers, ['INBOX'])


class TestRegleTaille(Banc):
    def test_taille_refusee_et_regle_existante_dite_sans_effet(self):
        d = regle('t', {'action': 'marquer_lu'})
        d['si'] = {'champ': 'taille_ko', 'op': 'plus_de', 'valeur': 10}
        self.assertEqual([e['code'] for e in regles.valider(d)], ['champ_non_releve'])
        s = self.services([msg(1)])
        s.cx.execute("INSERT INTO regle (id, nom, definition, ordre, statut, auteur, cree_le, modifie_le) "
                     "VALUES ('r-ancienne', 't', ?, 10, 'inactive', 'utilisateur', 'x', 'x')",
                     (regles.json.dumps(d),))
        s.ajouter_regle(regle('o', {'action': 'marquer_lu'}))
        avis = {r['nom']: r.get('sans_effet') for r in s.regles({})['regles']}
        self.assertEqual(avis, {'t': 'taille_non_relevee', 'o': None})


class TestAnnulationEnChaine(Banc):
    def test_conflit_bloque_les_operations_precedentes_du_meme_champ(self):
        s = self.services([msg(1, objet='x')])
        s.releve({})
        ids = self.regles_actives(s, regle('a', {'action': 'marquer_lu'}), regle('b', {'action': 'marquer_non_lu'}))
        plan = s.tri_apercu({'regles': ids})
        self.assertEqual([o['action'] for o in plan['operations']], ['marquer_lu', 'marquer_non_lu'])
        self.appliquer(s, plan)
        mid = s._vues()[0]['id']
        s.cx.execute('UPDATE message SET lu = 1 WHERE id = ?', (mid,))
        prevu = s.tri_apercu_annulation({}, id=plan['passe'])
        self.assertTrue(all(o['conflit_prevu'] for o in prevu['operations']))
        r = self.annuler(s, plan['passe'])
        self.assertEqual((r['annulees'], len(r['conflits']), r['restantes']), (0, 2, 2))
        self.assertTrue(s._vue(mid)['lu'])

    def test_controle_positif_autre_champ_annule(self):
        s = self.services([msg(1, objet='x')])
        s.releve({})
        ids = self.regles_actives(s, regle('a', {'action': 'drapeau'}), regle('b', {'action': 'marquer_lu'}))
        plan = s.tri_apercu({'regles': ids})
        self.appliquer(s, plan)
        mid = s._vues()[0]['id']
        s.cx.execute('UPDATE message SET lu = 0 WHERE id = ?', (mid,))
        r = self.annuler(s, plan['passe'])
        self.assertEqual((r['annulees'], len(r['conflits'])), (1, 1))
        self.assertFalse(s._vue(mid)['drapeau'])


class TestBrouillonAVerifier(Banc):
    def test_brouillon_a_verifier_conflit(self):
        s = self.services([msg(1, objet='x')])
        s.releve({})
        ids = self.regles_actives(s, regle('a', {'action': 'preparer_brouillon', 'modele': 'Merci.'}))
        plan = s.tri_apercu({'regles': ids})
        self.appliquer(s, plan)
        s.cx.execute("UPDATE brouillon SET a_verifier = 1 WHERE auteur = 'regle'")
        self.h.t += timedelta(minutes=1)
        prevu = s.tri_apercu_annulation({}, id=plan['passe'])
        self.assertEqual([o['conflit_prevu'] for o in prevu['operations']], ['brouillon_a_verifier'])
        r = self.annuler(s, plan['passe'])
        self.assertEqual(([c['motif'] for c in r['conflits']], r['restantes']), (['brouillon_a_verifier'], 1))
        self.assertEqual(s.cx.execute("SELECT statut FROM brouillon WHERE auteur = 'regle'").fetchone()[0], 'brouillon')
        s.cx.execute("UPDATE brouillon SET a_verifier = 0 WHERE auteur = 'regle'")
        r = self.annuler(s, plan['passe'])
        self.assertEqual((r['annulees'], r['conflits']), (1, []))
