# SPDX-License-Identifier: MIT
"""Contrat assistant-api § 3 : la voie B « Modèle sur cet ordinateur » refuse le port d'écoute de
Luz Mail lui-même — à la configuration (422) ET à l'usage (409, rien ne part) — et accepte un autre port local.
Le port est fourni par `Services.port_ecoute()`, depuis la MÉMOIRE du serveur (le fichier `port`
n'est plus lu ; tests de ce point : `boites/test_connexion_refusee.py`)."""
from __future__ import annotations

import os

from mail import assistant_api
from socle.http_local import ErreurHTTP
from tests.assistant_api.test_exigences_b import BaseApi


class TestPortDuModeleLocal(BaseApi):
    def local(self, port):
        return self.s.assistant_api_configurer({'fournisseur': 'local', 'format': 'chat', 'modele': 'm',
                                                'j_ai_lu': assistant_api.VERSION_LU, 'port': port})

    def fichier_port(self):
        return self.dossier / 'donnees' / 'port'

    def test_port_ecoute_fourni_par_services(self):
        # Le banc a assemblé un vrai serveur (puis l'a fermé) : son port est celui du fichier.
        self.assertEqual(self.s.port_ecoute(), self.serveur.server_port)

    def test_refus_du_port_de_luz_mail_et_acceptation_d_un_autre(self):
        port_luz = self.s.port_ecoute()
        self.assertIsNotNone(port_luz)
        with self.assertRaises(ErreurHTTP) as e:
            self.local(port_luz)
        self.assertEqual((e.exception.statut, e.exception.code), (422, 'port_luz_mail'))
        self.assertIn('celui de Luz Mail', e.exception.detail)
        self.assertNotEqual(self.faux.port, port_luz)
        c = self.local(self.faux.port)['config']                       # autre port local : accepté
        self.assertEqual(c['port'], self.faux.port)

    def test_refus_a_l_usage_si_le_port_est_devenu_celui_de_luz_mail(self):
        self.local(self.faux.port)
        self.s.port_serveur = self.faux.port   # relance : port neuf (en mémoire) = celui du modèle
        with self.assertRaises(ErreurHTTP) as e:
            self.envoyer()
        self.assertEqual((e.exception.statut, e.exception.code), (409, 'port_luz_mail'))
        self.assertEqual(self.faux.requetes, [])                         # rien n'est parti

    def test_port_inconnu_aucun_refus_pour_ce_motif(self):
        # Le fichier n'est plus lu, quel que soit son contenu
        port_luz = self.s.port_ecoute()
        self.fichier_port().write_text(str(self.faux.port), encoding='ascii')
        self.assertEqual(self.s.port_ecoute(), port_luz)
        for inconnu in (None, 'abc', 70000, 0, True):
            self.s.port_serveur = inconnu
            self.assertIsNone(self.s.port_ecoute(), repr(inconnu))
        self.assertEqual(self.local(self.faux.port)['config']['port'], self.faux.port)


if __name__ == '__main__':
    import unittest
    unittest.main()
