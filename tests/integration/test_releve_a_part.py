# SPDX-License-Identifier: MIT
"""La relève tourne dans son propre fil : réponse immédiate, état qui avance, arrêt entre deux messages, reprise sans
perte ni doublon, lectures servies et écritures refusées pendant ce temps, fermeture du programme, base partagée."""
from __future__ import annotations

import dataclasses
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from mail.connecteurs.factice import Factice
from mail.donnees_demo import MESSAGES_DEMO
from mail.services import PENDANT_RELEVE_REFUSEES, RELEVE_EN_COURS, Services
from socle import stockage
from socle.http_local import ErreurHTTP


def messages(n, dossiers=('INBOX', 'Factures', 'Voyages')):
    modele = MESSAGES_DEMO['pro'][0]
    return [dataclasses.replace(modele, uid=i // len(dossiers) + 1, dossier=dossiers[i % len(dossiers)],
                                message_id='<m%d@essai.invalid>' % i) for i in range(n)]


class Lent:
    """Factice dont chaque `relever` attend la porte (ou un arrêt demandé)."""

    def __init__(self, interne, porte, services):
        self.interne, self.porte, self.services, self.appels = interne, porte, services, 0

    def __getattr__(self, nom):
        return getattr(self.interne, nom)

    def relever(self, dossier, depuis_uid, contexte):
        self.appels += 1
        while not self.porte.wait(0.01):
            if self.services[0]._arret.is_set():
                break
        return self.interne.relever(dossier, depuis_uid, contexte)


class TestReleveAPart(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.porte = threading.Event()
        self.ref = []
        self.svc = self.services('a', messages(12))

    def tearDown(self):
        self.porte.set()
        for s in self.ref:
            s.fermer()
            self.assertFalse(s._fil_releve is not None and s._fil_releve.is_alive())
        self.tmp.cleanup()

    def services(self, nom, msgs):
        d = Path(self.tmp.name) / nom
        boite = []
        s = Services(d / 'base.sqlite', d / 'journal',
                     [('essai', 'Essai', 'moi@essai.invalid', Lent(Factice(msgs), self.porte, boite))])
        boite.append(s)
        self.ref.append(s)
        return s

    def attendre(self, condition, delai=10):
        fin = time.monotonic() + delai
        while not condition():
            self.assertLess(time.monotonic(), fin, 'délai dépassé')
            time.sleep(0.01)

    def finie(self, s):
        self.attendre(lambda: s.releve_etat({})['etat'] != 'en_cours')
        return s.releve_etat({})

    def ids(self, s):
        return sorted(l[0] for l in s.cx.execute('SELECT message_id FROM message'))

    def test_reponse_immediate_etat_qui_avance_et_une_seule_releve(self):
        self.assertEqual(self.svc.releve_etat({})['etat'], 'repos')
        t = time.monotonic()
        r = self.svc.releve_lancer({})
        self.assertLess(time.monotonic() - t, 0.5)
        self.assertEqual((r.statut, dict(r)), (202, {'releve': 'en_cours'}))
        self.attendre(lambda: self.svc.releve_etat({}).get('dossier') == 'Factures')
        e = self.svc.releve_etat({})
        self.assertEqual((e['etat'], e['boite'], e['dossiers_faits'], e['dossiers_total']), ('en_cours', 'essai', 0, 3))
        with self.assertRaises(ErreurHTTP) as c:
            self.svc.releve_lancer({})
        self.assertEqual((c.exception.statut, c.exception.code), (409, 'releve_en_cours'))
        self.porte.set()
        e = self.finie(self.svc)
        self.assertEqual((e['etat'], e['recus'], e['dossiers_faits'], e['resultat']['nouveaux']), ('finie', 12, 3, 12))
        self.assertEqual(self.svc.releve_lancer({}).statut, 202)      # la suivante est permise
        self.finie(self.svc)

    def test_lectures_servies_ecritures_refusees_pendant(self):
        self.porte.set()
        self.svc.releve({})
        self.porte.clear()
        avant = self.svc.messages({})
        self.svc.releve_lancer({})
        self.attendre(lambda: self.svc.connecteurs['essai'].appels >= 2)
        self.assertEqual(self.svc.messages({}), avant)
        mid = self.svc.cx.execute('SELECT id FROM message LIMIT 1').fetchone()[0]
        self.assertEqual(self.svc.message({}, id=mid)['id'], mid)
        for nom, args in (('tri_appliquer', ({}, 1)), ('tri_annuler', ({}, 1)), ('corbeille_executer', ({},)),
                          ('envoi_executer', ({}, 1)), ('boite_libelles_reporter', ({}, 'essai')),
                          ('assistant_accepter', ({}, 1)), ('boite_retirer', ({}, 'essai'))):
            with self.assertRaises(ErreurHTTP) as c:
                getattr(self.svc, nom)(*args)
            self.assertEqual((c.exception.statut, c.exception.detail), (409, RELEVE_EN_COURS), nom)
        self.porte.set()
        self.finie(self.svc)

    def test_toutes_les_ecritures_sont_gardees(self):
        for nom in PENDANT_RELEVE_REFUSEES:
            self.assertTrue(hasattr(getattr(self.svc, nom), '__wrapped__'), nom)

    def test_page_dit_le_meme_refus(self):
        app = (Path(__file__).resolve().parents[2] / 'mail' / 'web' / 'app.js').read_text(encoding='utf-8')
        self.assertIn("releve_en_cours: '" + RELEVE_EN_COURS + "'", app)
        with self.assertRaises(ErreurHTTP) as c:        # après la relève : plus ce refus-là
            self.svc.tri_appliquer({}, 1)
        self.assertNotEqual(c.exception.code, 'releve_en_cours')

    def test_arret_entre_deux_messages_puis_reprise_sans_perte_ni_doublon(self):
        ecrire = self.svc._ecrire_message
        vus, connexions = [], []

        def ecrire_puis_arreter(*a, **k):
            vus.append(a[1].message_id)
            connexions.append(self.svc.cx)
            if len(vus) == 2:
                self.svc.releve_arreter({})
            return ecrire(*a, **k)
        self.svc._ecrire_message = ecrire_puis_arreter
        self.porte.set()
        self.svc.releve_lancer({})
        e = self.finie(self.svc)
        self.assertEqual((e['etat'], e['resultat']['arretee'], e['resultat']['nouveaux'], e['recus']),
                         ('arretee', True, 2, 2))
        self.assertEqual(self.ids(self.svc), sorted(vus))
        self.assertTrue(connexions and all(c is not self.svc.cx for c in connexions))   # le fil a sa connexion
        b = self.svc.cx.execute('SELECT etat, motif, derniere_releve FROM boite').fetchone()
        self.assertEqual(b, ('pret', 'releve_incomplete', None))
        journal = [json.loads(l[0]) for l in self.svc.cx.execute(
            "SELECT details FROM journal_action WHERE evenement = 'releve'")]
        self.assertTrue(journal[-1].get('interrompue'), journal)
        self.svc._ecrire_message = ecrire
        self.svc.releve_lancer({})
        e = self.finie(self.svc)
        self.assertEqual((e['etat'], e['resultat']['nouveaux']), ('finie', 10))
        temoin = self.services('b', messages(12))
        temoin.releve({})
        self.assertEqual(self.ids(self.svc), self.ids(temoin))
        self.assertEqual(len(self.ids(self.svc)), 12)
        places = 'SELECT dossier, uid FROM message ORDER BY message_id'
        self.assertEqual(self.svc.cx.execute(places).fetchall(), temoin.cx.execute(places).fetchall())

    def test_ecritures_croisees_sans_base_verrouillee(self):
        self.svc.releve_lancer({})
        self.attendre(lambda: self.svc.connecteurs['essai'].appels >= 1)
        # la page tient une écriture pendant que le fil veut écrire : il attend, il n'échoue pas
        with stockage.transaction(self.svc.cx):
            self.svc.reglages_modifier({'theme': 'sombre'})
            self.porte.set()
            time.sleep(0.3)
        for theme in ('clair', 'systeme') * 20:
            self.svc.reglages_modifier({'theme': theme})
        e = self.finie(self.svc)
        self.assertEqual((e['etat'], e['resultat']['erreurs'], e['resultat']['nouveaux']), ('finie', [], 12))

    def test_fermeture_pendant_une_releve(self):
        self.svc.releve_lancer({})
        self.attendre(lambda: self.svc.connecteurs['essai'].appels >= 1)
        fil = self.svc._fil_releve
        t = time.monotonic()
        self.svc.fermer()
        self.assertLess(time.monotonic() - t, 10)
        self.assertFalse(fil.is_alive())
        e = self.svc.releve_etat({})
        self.assertEqual((e['etat'], e['resultat']['arretee']), ('arretee', True))


class TestRoleAnnonce(unittest.TestCase):
    def test_role_annonce_servi_par_dossier(self):
        with tempfile.TemporaryDirectory() as d:
            f = Factice(messages(3, ('INBOX', 'Corbeille', 'Poubelle')), dossiers_annonces={'Corbeille': 'corbeille'})
            s = Services(Path(d) / 'base.sqlite', Path(d) / 'journal', [('essai', 'Essai', 'moi@essai.invalid', f)])
            try:
                s.releve({})
                vus = {x['nom']: x['role_annonce'] for x in s.boites({})['boites'][0]['dossiers']}
            finally:
                s.fermer()
        self.assertEqual(vus, {'INBOX': False, 'Corbeille': True, 'Poubelle': False})


if __name__ == '__main__':
    unittest.main()
