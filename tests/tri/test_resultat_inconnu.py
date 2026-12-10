# SPDX-License-Identifier: MIT
"""Action faite chez le fournisseur sans que la base le sache : « à rapprocher » jusqu'à une relève complète."""
from __future__ import annotations

import sqlite3

from mail.connecteur import ActionRefusee, ServeurIndisponible
from mail.connecteurs.factice import Factice
from mail.services import Services, copies_avant_migration
from tests.integration.test_regles_et_robustesse import REGLE, Base, brut

TROP_GRAND = 2 ** 64      # refusé par SQLite à l'écriture : la base échoue après le succès du serveur


class Arret(BaseException):
    """Programme arrêté pendant l'appel au serveur."""


class Fournisseur(Factice):
    def __init__(self, messages, mode=None, **options):
        super().__init__(messages, **options)
        self.mode, self.appels = mode, 0

    def appliquer(self, operation, contexte):
        self.appels += 1
        place = super().appliquer(operation, contexte)
        if self.mode == 'base':
            return {'dossier': operation['dossier'], 'uid': 7, 'uidvalidity': TROP_GRAND}
        if self.mode == 'perdue':
            raise ServeurIndisponible('délai dépassé')
        if self.mode == 'arret':
            raise Arret()
        if self.mode == 'refus':
            raise ActionRefusee('refusé')
        return place

    def corbeille(self, message, jeton, contexte):
        preuve = super().corbeille(message, jeton, contexte)
        return dict(preuve or {}, uid_cible=TROP_GRAND) if self.mode == 'base' else preuve


class TestResultatInconnu(Base):
    def intentions(self, s):
        return s.cx.execute('SELECT count(*) FROM intention').fetchone()[0]

    def test_ecriture_locale_en_echec_apres_succes(self):
        c = Fournisseur([brut(1, 'Lettre 1')], mode='base')
        s = self.services(c)
        _plan, bilan = self.appliquer(s, REGLE)
        self.assertEqual((bilan['appliquees'], bilan['echecs'], bilan['conflits']), (0, [], []))
        self.assertEqual([x['motif'] for x in bilan['a_rapprocher']], ['a_rapprocher'])
        self.assertEqual(self.intentions(s), 1)
        evenements = [l[0] for l in s.cx.execute('SELECT evenement FROM journal_action')]
        self.assertIn('operation_a_rapprocher', evenements)
        # action suivante refusée sans appel au serveur
        c.mode, avant = None, c.appels
        _plan, bilan = self.appliquer(s, REGLE)
        self.assertEqual((bilan['appliquees'], len(bilan['a_rapprocher']), c.appels), (0, 1, avant))
        # relève complète : libéré
        s.releve({})
        self.assertEqual(self.intentions(s), 0)
        _plan, bilan = self.appliquer(s, REGLE)
        self.assertEqual((bilan['appliquees'], bilan['a_rapprocher']), (1, []))

    def test_deplacement_par_le_tri_puis_ecriture_locale_en_echec(self):
        deplacer = dict(REGLE, alors=[{'action': 'deplacer', 'dossier': 'Classe'}])
        c = Fournisseur([brut(1, 'Lettre 1')], mode='base')
        s = self.services(c)
        _plan, bilan = self.appliquer(s, deplacer)
        self.assertEqual((bilan['appliquees'], bilan['echecs'], bilan['conflits']), (0, [], []))
        self.assertEqual([x['motif'] for x in bilan['a_rapprocher']], ['a_rapprocher'])
        self.assertEqual([d for d, _ in c._boite], ['Classe'])
        self.assertEqual(self.intentions(s), 1)
        # action suivante refusée sans appel au serveur
        c.mode, avant = None, c.appels
        _plan, bilan = self.appliquer(s, REGLE)
        self.assertEqual((bilan['appliquees'], len(bilan['a_rapprocher']), c.appels), (0, 1, avant))
        # relève complète : libéré, le message est vu dans son nouveau dossier
        s.releve({})
        self.assertEqual(self.intentions(s), 0)
        self.assertEqual([v['dossier'] for v in s._vues()], ['Classe'])
        _plan, bilan = self.appliquer(s, REGLE)
        self.assertEqual((bilan['appliquees'], bilan['a_rapprocher']), (1, []))

    def test_reponse_perdue(self):
        s = self.services(Fournisseur([brut(1, 'Lettre 1')], mode='perdue'))
        _plan, bilan = self.appliquer(s, REGLE)
        self.assertEqual((len(bilan['a_rapprocher']), bilan['conflits']), (1, []))
        self.assertEqual(self.intentions(s), 1)

    def test_refus_du_serveur_reste_un_echec(self):
        s = self.services(Fournisseur([brut(1, 'Lettre 1')], mode='refus'))
        _plan, bilan = self.appliquer(s, REGLE)
        self.assertEqual(([x['motif'] for x in bilan['echecs']], bilan['a_rapprocher']), (['action_refusee'], []))
        self.assertEqual(self.intentions(s), 0)

    def test_releve_partielle_ne_libere_pas(self):
        c = Fournisseur([brut(1, 'Lettre 1')], mode='perdue')
        s = self.services(c)
        self.appliquer(s, REGLE)
        c.dossiers = lambda contexte: (_ for _ in ()).throw(OSError('coupé'))
        s.releve({})
        self.assertEqual(self.intentions(s), 1)

    def test_arret_entre_intention_et_ecriture(self):
        c = Fournisseur([brut(1, 'Lettre 1')], mode='arret')
        s = self.services(c)
        plan = s.tri_apercu({'definitions': [REGLE]})
        with self.assertRaises(Arret):
            s.tri_appliquer({'jeton': plan['jeton'], 'empreinte': plan['empreinte']}, id=plan['passe'])
        chemin, journal = s.chemin_base, s.dossier_journal
        s.fermer()
        c2 = Fournisseur([brut(1, 'Lettre 1')])
        s2 = Services(chemin, journal, [('pro', 'Pro', 'pro@exemple.invalid', c2)])
        self.addCleanup(s2.fermer)
        _plan, bilan = self.appliquer(s2, REGLE)
        self.assertEqual((bilan['appliquees'], len(bilan['a_rapprocher']), c2.appels), (0, 1, 0))
        s2.releve({})
        _plan, bilan = self.appliquer(s2, REGLE)
        self.assertEqual((bilan['appliquees'], c2.appels), (1, 1))

    def test_corbeille_deplacee_sans_ecriture_locale(self):
        c = Fournisseur([brut(1, 'Lettre 1')], mode='base', corbeille=True,
                        dossiers_annonces={'Corbeille': 'corbeille'})
        s = self.services(c)
        mid = s._vues()[0]['id']
        a = s.corbeille_apercu({'messages': [mid]})
        r = s.corbeille_executer({'messages': [mid], 'jeton': a['jeton'], 'empreinte': a['empreinte']})
        self.assertEqual((r['deplaces'], [x['message_id'] for x in r['a_rapprocher']]), ([], [mid]))
        self.assertEqual([x['motif'] for x in s.corbeille_apercu({'messages': [mid]})['ecartes']], ['a_rapprocher'])
        s.releve({})
        self.assertEqual(self.intentions(s), 0)

    def test_base_d_avant(self):
        s = self.services(Factice([brut(1, 'Lettre 1')]))
        chemin, journal = s.chemin_base, s.dossier_journal
        s.cx.execute('DROP TABLE intention')
        s.fermer()
        avant = copies_avant_migration(chemin)
        s2 = Services(chemin, journal, [('pro', 'Pro', 'pro@exemple.invalid', Factice([brut(1, 'Lettre 1')]))])
        self.addCleanup(s2.fermer)
        self.assertEqual(s2.cx.execute('SELECT count(*) FROM intention').fetchone()[0], 0)
        nouvelles = [p for p in copies_avant_migration(chemin) if p not in avant]
        self.assertEqual(len(nouvelles), 1)
        cx = sqlite3.connect(str(nouvelles[0]))
        try:
            self.assertEqual(cx.execute('SELECT count(*) FROM message').fetchone()[0], 1)
            self.assertIsNone(cx.execute("SELECT 1 FROM sqlite_master WHERE name = 'intention'").fetchone())
        finally:
            cx.close()
