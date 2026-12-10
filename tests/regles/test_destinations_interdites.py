# SPDX-License-Identifier: MIT
"""Aucune règle n'envoie un message vers la corbeille ou les indésirables, même par « archiver » ; la simulation
et l'aperçu d'un tri ignorent les messages qui y sont déjà. Faux serveur de `tests/imap/` seulement."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from mail.connecteurs import imap_smtp
from mail.lancer import assembler
from tests.imap import faux_imap as fx
from tests.imap.test_imap import message
from tests.imap.test_releve_et_dossiers_existants import HOTE, Banc, suppressions


def deplacements(s, depuis=0):
    return [c for c in s.commandes[depuis:] if re.search(r'\bUID (MOVE|COPY)\b', c, re.I)]


def regle(action):
    return {'format': 1, 'nom': 'Toute la boîte', 'si': {'champ': 'boite', 'op': 'egal', 'valeur': 'essai'},
            'alors': [{'action': action}]}


class TestReglageArchive(unittest.TestCase):
    def erreurs(self, **v):
        return imap_smtp.verifier_reglage(imap_smtp.Reglage(hote='127.0.0.1', port=993, identifiant='x', **v))

    def test_archive_au_nom_de_corbeille_refusee(self):
        for nom in ('Trash', 'Corbeille', 'Spam', 'Indésirables'):
            self.assertIn('dossier_archive', self.erreurs(dossier_archive=nom), nom)

    def test_archive_egale_a_la_corbeille_reglee_refusee(self):
        self.assertIn('dossier_archive', self.erreurs(dossier_archive='Rebut', dossier_corbeille='Rebut'))

    def test_archive_ordinaire_acceptee(self):
        self.assertEqual(self.erreurs(dossier_archive='Classes'), [])


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestArchiverJamaisVersCorbeille(Banc):
    def serveur(self):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle)
        self.a_fermer.append(s.arreter)
        s.boites['INBOX'].ajouter(message(1))
        return s

    def assembler(self, s, **reglage):
        desc = {'id': 'essai', 'nom_affiche': 'Essai', 'adresse': 'moi@exemple.invalid', 'hote': HOTE, 'port': s.port,
                'identifiant': fx.IDENTIFIANT, 'tls': 'implicite', 'fichier_ca': self.cert, 'delai_s': 5}
        desc.update(reglage)
        serveur, svc = assembler(Path(self.tmp.name, 'donnees'), boites_imap=[desc],
                                 secrets={'essai': lambda: fx.MOT_DE_PASSE})
        self.a_fermer += [serveur.server_close, svc.fermer]
        svc.releve({})
        return svc

    def archiver(self, svc):
        ids = [v['id'] for v in svc._vues() if v['dossier'] == 'INBOX']
        g = svc.groupe_apercu({'messages': ids, 'action': 'archiver'})
        return svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])

    def verifier_refus(self, s, svc):
        d = len(s.commandes)
        r = self.archiver(svc)
        self.assertEqual(r['appliquees'], 0)
        self.assertEqual(deplacements(s, d), [])
        self.assertEqual(suppressions(s), [])
        self.assertEqual(sorted(s.boites['INBOX'].messages), [1])

    def test_archive_reglee_sur_un_dossier_annonce_corbeille(self):
        s = self.serveur()
        s.boites['Rebut'] = fx.Boite(uidvalidity=9, attributs=('\\Trash',))
        self.verifier_refus(s, self.assembler(s, dossier_archive='Rebut'))

    def test_archive_reglee_sur_un_dossier_annonce_indesirables(self):
        s = self.serveur()
        s.boites['Rebut'] = fx.Boite(uidvalidity=9, attributs=('\\Junk',))
        self.verifier_refus(s, self.assembler(s, dossier_archive='Rebut'))

    def test_archive_choisie_seule_au_nom_de_corbeille(self):
        s = self.serveur()
        s.boites['Corbeille'] = fx.Boite(uidvalidity=9, attributs=('\\Archive',))
        self.verifier_refus(s, self.assembler(s))

    def test_archive_egale_a_la_corbeille_reglee(self):
        s = self.serveur()
        s.boites['Rebut'] = fx.Boite(uidvalidity=9)
        svc = self.assembler(s)
        svc.connecteurs['essai'].reglage = imap_smtp.Reglage(**dict(
            svc.connecteurs['essai'].reglage.__dict__, dossier_archive='Rebut', dossier_corbeille='Rebut'))
        self.verifier_refus(s, svc)

    def test_archive_ordinaire_toujours_permise(self):
        s = self.serveur()
        s.boites['Classes'] = fx.Boite(uidvalidity=9)
        svc = self.assembler(s, dossier_archive='Classes')
        self.assertEqual(self.archiver(svc)['appliquees'], 1)
        self.assertEqual(len(s.boites['Classes'].messages), 1)


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestTriHorsCorbeille(Banc):
    def preparer(self):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle)
        self.a_fermer.append(s.arreter)
        s.boites['INBOX'].ajouter(message(1))
        s.boites['Trash'] = fx.Boite(uidvalidity=9, attributs=('\\Trash',))
        s.boites['Trash'].ajouter(message(2))
        s.boites['Spam'] = fx.Boite(uidvalidity=10, attributs=('\\Junk',))
        s.boites['Spam'].ajouter(message(3))
        svc = self.services(s, releve=True)
        self.assertEqual(sorted(v['dossier'] for v in svc._vues()), ['INBOX', 'Spam', 'Trash'])   # contrôle positif
        return s, svc

    def dossiers(self, svc, plan):
        return sorted(svc._vue(o['message_id'])['dossier'] for o in plan['operations'])

    def test_simulation_ignore_corbeille_et_indesirables(self):
        _s, svc = self.preparer()
        self.assertEqual(self.dossiers(svc, svc.tri_simuler({'definitions': [regle('marquer_lu')]})), ['INBOX'])

    def test_apercu_et_application_ignorent_corbeille_et_indesirables(self):
        s, svc = self.preparer()
        g = svc.tri_apercu({'definitions': [regle('marquer_lu')]})
        self.assertEqual(self.dossiers(svc, g), ['INBOX'])
        r = svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])
        self.assertEqual(r['appliquees'], 1)
        self.assertFalse(any('\\Seen' in s.boites[n].messages[1][0] for n in ('Trash', 'Spam')))
        self.assertEqual(suppressions(s), [])


if __name__ == '__main__':
    unittest.main()
