# SPDX-License-Identifier: MIT
"""Libellés du fournisseur posés par les règles de l'utilisateur, contre le FAUX serveur de `tests/imap/` (sa conformité à
un vrai serveur reste ⚪). Contrats : `contrats/http-routes.md` § « Origine du nom », `contrats/connecteur-boite.md`."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from unittest import mock

from mail import services as services_mod
from tests.imap import faux_imap as fx
from tests.imap.test_imap import message
from tests.imap.test_releve_et_dossiers_existants import Banc, suppressions


def libelles(s, depuis=0):
    return [re.sub(r'^\S+ ', '', l) for l in s.commandes[depuis:] if 'X-GM-LABELS' in l.upper()]


def poses(s, depuis=0):
    return [l for l in libelles(s, depuis) if l.startswith('UID STORE')]


def interdits(s):
    return [l for l in s.commandes if re.search(r'\b(EXPUNGE|CLOSE)\b|\\DELETED', l, re.I)]


def regle(nom):
    return {'format': 1, 'nom': 'Étiqueter ' + nom, 'si': {'champ': 'boite', 'op': 'egal', 'valeur': 'essai'},
            'alors': [{'action': 'etiqueter', 'etiquette': nom}]}


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestLibellesParRegles(Banc):
    def serveur(self, n=2, **k):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, libelles=True, **k)
        self.a_fermer.append(s.arreter)
        for i in range(1, n + 1):
            s.boites['INBOX'].ajouter(message(i))
        return s

    def trier(self, svc, nom, auteur='utilisateur'):
        rid = svc.ajouter_regle(regle(nom), auteur=auteur)
        if auteur == 'ia':          # une règle de l'assistant n'entre dans une passe qu'activée par l'utilisateur
            svc.regle_activer({'actif': True}, id=rid)
        a = svc.tri_apercu({'regles': [rid]})
        r = svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte']}, id=a['passe'])
        return a, r

    def reporter(self, svc):
        a = svc.boite_libelles_reporter({}, id='essai')
        if a['passe']:
            svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte']}, id=a['passe'])
        return a

    def traces(self, svc, passe):
        return [l[0] for l in svc.cx.execute('SELECT libelle FROM operation WHERE passe_id = ? ORDER BY rang', (passe,))]

    def journal(self, svc):
        return ''.join(p.read_text(encoding='utf-8') for p in Path(svc.dossier_journal).rglob('*') if p.is_file())

    def motifs(self, svc):
        return [json.loads(l[0]).get('motif') for l in svc.cx.execute(
            "SELECT details FROM journal_action WHERE evenement = 'libelle_non_reporte'")]

    def test_regle_de_l_utilisateur_etiquette_neuve_posee_puis_retiree(self):
        s = self.serveur()
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        d = len(s.commandes)
        a, r = self.trier(svc, 'LuzEssai')
        self.assertEqual(a['libelles'], {'reportes': [{'signe': '+', 'etiquette': 'LuzEssai'}], 'non_reportes': []})
        self.assertEqual((r['appliquees'], r['conflits'], r['echecs']), (2, [], []))
        self.assertEqual(sorted(poses(s, d)), ['UID STORE 1 +X-GM-LABELS (LuzEssai)', 'UID STORE 2 +X-GM-LABELS (LuzEssai)'])
        self.assertEqual(self.traces(svc, a['passe']), [1, 1])
        self.assertIn('imap_libelle_commande', self.journal(svc))
        self.assertIn('UID STORE 1 +X-GM-LABELS (LuzEssai)', self.journal(svc))
        d = len(s.commandes)
        p = svc.tri_apercu_annulation({}, id=a['passe'])
        svc.tri_annuler({'jeton': p['jeton']}, id=a['passe'])
        self.assertEqual(sorted(poses(s, d)), ['UID STORE 1 -X-GM-LABELS (LuzEssai)', 'UID STORE 2 -X-GM-LABELS (LuzEssai)'])
        self.assertEqual((suppressions(s), interdits(s)), ([], []))

    def test_regle_de_l_assistant_zero_commande(self):
        s = self.serveur()
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        d = len(s.commandes)
        a, r = self.trier(svc, 'NomChoisiParLAssistant', auteur='ia')
        self.assertEqual(a['libelles']['reportes'], [])
        self.assertEqual([e['motif'] for e in a['libelles']['non_reportes']], ['etiquette_neuve'])
        self.assertEqual(r['appliquees'], 2)
        self.assertEqual((libelles(s, d), self.traces(svc, a['passe'])), ([], [0, 0]))
        self.assertEqual(self.reporter(svc)['passe'], None, 'report : jamais un nom de l’assistant')
        self.assertEqual(libelles(s, d), [])

    def test_proposition_de_l_assistant_jamais_reportee_ensuite(self):
        s = self.serveur(n=3)
        svc = self.services(s, releve=True)
        mids = sorted(v['id'] for v in svc._vues())[:2]
        ops = [{'message_id': m, 'action': 'etiqueter', 'parametres': {'etiquette': 'Piege'}} for m in mids]
        svc.boite_libelles({'actif': True}, id='essai')
        d0 = len(s.commandes)
        plan = svc._plan_proposition(ops)
        a = svc._enregistrer_passe({'proposition': 'prop-essai', 'operations': ops}, plan, 'tri_apercu')
        self.assertEqual(a['libelles']['non_reportes'], [{'etiquette': 'Piege', 'motif': 'proposition_assistant',
                                                          'operations': 2}])
        svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte']}, id=a['passe'])
        self.assertEqual((libelles(s, d0), self.motifs(svc)), ([], ['proposition_assistant'] * 2))
        self.assertEqual(svc.cx.execute("SELECT count(*) FROM message_etiquette WHERE auteur = 'utilisateur'").fetchone(),
                         (2,), 'posée comme un geste à la main : seule la passe dit l’origine')
        svc.boite_libelles({'actif': True}, id='essai')
        d = len(s.commandes)
        rep = self.reporter(svc)
        self.assertEqual((rep['passe'], rep['non_reportables']), (None, 2))
        a, r = self.trier(svc, 'Piege', auteur='ia')         # une règle reprend le nom : pas de raccourci
        self.assertEqual((r['appliquees'], libelles(s, d)), (1, []))
        self.assertEqual([e['motif'] for e in a['libelles']['non_reportes']], ['etiquette_neuve'])

    def test_reporter_maintenant_prend_les_regles_et_avance(self):
        s = self.serveur(n=3)
        svc = self.services(s, releve=True)
        self.trier(svc, 'Clients')                           # réglage éteint : étiquettes locales, auteur `regle`
        self.trier(svc, 'Été')
        self.trier(svc, 'Assistant', auteur='ia')
        self.assertEqual(svc.cx.execute("SELECT count(*) FROM message_etiquette WHERE auteur = 'regle'").fetchone(), (9,))
        svc.boite_libelles({'actif': True}, id='essai')
        d = len(s.commandes)
        with mock.patch.object(services_mod, 'PASSE_IMAP_MAX', 2):
            a1 = self.reporter(svc)
            a2 = self.reporter(svc)
            a3 = self.reporter(svc)
            a4 = self.reporter(svc)
        # « Été » part aussi ; seules les 3 étiquettes de la règle de l'assistant restent locales
        self.assertEqual((len(a1['operations']), a1['restants'], a1['non_reportables']), (2, 4, 3))
        self.assertIn('reste à faire : 4', a1['phrase'])
        self.assertIn('3 étiquettes non reportées', a1['phrase'])
        self.assertEqual((len(a2['operations']), a2['restants']), (2, 2))
        self.assertEqual((len(a3['operations']), a3['restants']), (2, 0))
        self.assertEqual(a4['passe'], None)
        self.assertEqual(sorted(poses(s, d)), sorted(['UID STORE %d +X-GM-LABELS (Clients)' % u for u in (1, 2, 3)]
                                                     + ['UID STORE %d +X-GM-LABELS ("&AMk-t&AOk-")' % u for u in (1, 2, 3)]))
        self.assertEqual(interdits(s), [])

    def test_nom_avec_accent_part_encode(self):
        s = self.serveur()
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        d = len(s.commandes)
        a, r = self.trier(svc, 'Sécurité')
        self.assertEqual(a['libelles'], {'reportes': [{'signe': '+', 'etiquette': 'Sécurité'}], 'non_reportes': []})
        self.assertEqual((r['appliquees'], r['echecs']), (2, []), 'étiquette locale posée')
        self.assertEqual(sorted(poses(s, d)), ['UID STORE %d +X-GM-LABELS ("S&AOk-curit&AOk-")' % u for u in (1, 2)])
        self.assertEqual(self.motifs(svc), [])
        # à la main aussi : encodé
        d = len(s.commandes)
        g = svc.groupe_apercu({'messages': sorted(v['id'] for v in svc._vues()), 'action': 'etiqueter',
                               'etiquette': 'Vidéo'})
        r = svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])
        self.assertEqual((r['appliquees'], sorted(poses(s, d))),
                         (2, ['UID STORE %d +X-GM-LABELS ("Vid&AOk-o")' % u for u in (1, 2)]))

    def test_refus_du_serveur_au_journal_et_non_applique(self):
        for option, attendu in (({'libelle_refuse': '[CANNOT] nom de libelle refuse'}, 'nom de libelle refuse'),
                                ({'bad_au_store': 1}, 'incompris')):
            with self.subTest(option=option):
                s = self.serveur(n=1, **({'bad_au_store': 1} if 'bad_au_store' in option else {}))
                if 'libelle_refuse' in option:
                    s.libelle_refuse = option['libelle_refuse']
                svc = self.services(s, releve=True, sous='d-%s' % next(iter(option)))
                svc.boite_libelles({'actif': True}, id='essai')
                a, r = self.trier(svc, 'LuzEssai')
                self.assertEqual(r['appliquees'], 0)
                statut = svc.cx.execute('SELECT statut, libelle FROM operation WHERE passe_id = ?', (a['passe'],)).fetchall()
                self.assertEqual(statut, [('conflit', 0)])
                j = self.journal(svc)
                self.assertIn('imap_libelle_refuse', j)
                self.assertIn(attendu, j)
                self.assertNotIn('LuzEssai', [e for v in svc._vues() for e in v['etiquettes']], 'base revenue')


if __name__ == '__main__':
    unittest.main()
