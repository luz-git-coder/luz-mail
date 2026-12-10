# SPDX-License-Identifier: MIT
"""Garanties génériques remises sous test après le retrait de la connexion Microsoft.
- plancher TLS 1.2 des connexions IMAP et SMTP (certificat et nom d'hôte vérifiés).
- lien d'aide d'un préréglage rendu par le service seulement s'il commence par `https://`.
- en mode trousseau, l'affichage d'une boîte ne lit jamais le trousseau (ni `existe`, ni `lire`).
- une ligne fautive présente seulement dans le `-wal` est refusée comme dans le fichier principal, sans rien
  modifier ; une base saine dont le `-wal` ne porte que des lignes valides s'ouvre.
Contrats : `contrats/connecteur-boite.md`. Aucun réseau hors du faux serveur de `tests/imap/` (127.0.0.1) ; l'outil du
trousseau n'est jamais lancé (le banc de `tests/boites/` remplace `subprocess.run` du module coffre)."""
from __future__ import annotations

import os
import shutil
import ssl
import tempfile
import unittest
import warnings
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mail import services as module_services
from mail.connecteurs import envoi_smtp, imap_smtp
from mail.gestion_boites import GestionBoites
from mail.services import SCHEMA, VERSION_CONTRAT, Services
from socle import coffre as module_coffre
from socle import stockage
from socle.coffre import CoffreSession
from tests.boites.test_boites import Base as BaseBoites
from tests.stockage.test_migration_base import _ids_actuels, _schema_avec, _sha, interdit


class TestPlancherTLS(unittest.TestCase):
    """Plancher TLS 1.2, SMTP et IMAP. Le contexte par défaut de Python 3.10+ a déjà 1.2 pour
    plancher : il est donc remplacé par un contexte au plancher BAS (TLS 1.0), et le code doit le relever lui-même."""

    @staticmethod
    def _contexte_bas(*a, **k):
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', DeprecationWarning)
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.minimum_version = ssl.TLSVersion.TLSv1
        return ctx

    def _verifier(self, fabriquer):
        self.assertNotEqual(self._contexte_bas().minimum_version, ssl.TLSVersion.TLSv1_2)   # contrôle : départ bas
        with mock.patch.object(ssl, 'create_default_context', self._contexte_bas):
            ctx = fabriquer()
        self.assertEqual(ctx.minimum_version, ssl.TLSVersion.TLSv1_2)
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)

    def test_smtp_plancher_tls_1_2(self):
        self._verifier(lambda: envoi_smtp._contexte_tls(None))

    def test_imap_plancher_tls_1_2(self):
        faux = SimpleNamespace(reglage=SimpleNamespace(fichier_ca=None))
        self._verifier(lambda: imap_smtp.ImapSmtp._contexte_tls(faux))

    def test_assistant_par_cle_plancher_tls_1_2(self):
        from mail import client_ia
        self._verifier(client_ia.contexte_tls)


class TestAideHttpsStrict(unittest.TestCase):
    """Le filtre est celui du SERVICE (`GestionBoites.prereglages`), pas celui des données."""

    def test_aide_https_seulement(self):
        modele = dict(next(iter(imap_smtp.PREREGLAGES.values())))
        cas = {'ok': 'https://exemple.invalid/aide', 'http': 'http://exemple.invalid/aide',
               'js': 'javascript:alert(1)', 'espace': ' https://exemple.invalid/aide',
               'majuscules': 'HTTPS://exemple.invalid/aide', 'nombre': 443, 'absent': None}
        faux = {n: dict(modele, aide=v) for n, v in cas.items()}
        with mock.patch.object(imap_smtp, 'PREREGLAGES', faux):
            rendu = GestionBoites.prereglages(SimpleNamespace(coffre=None), {})['prereglages']
        aides = {p['id']: p['aide'] for p in rendu}
        self.assertEqual(aides['ok'], 'https://exemple.invalid/aide')        # contrôle positif
        for n in cas:
            if n != 'ok':
                self.assertIsNone(aides[n], n)


class CoffreCompteur(CoffreSession):
    """Coffre de session qui se dit « trousseau » et compte chaque interrogation d'un secret."""
    moteur = 'trousseau-macos'

    def __init__(self):
        super().__init__()
        self.appels = []

    def existe(self, nom):
        self.appels.append(('existe', nom))
        return super().existe(nom)

    def lire(self, nom):
        self.appels.append(('lire', nom))
        return super().lire(nom)


class TestTrousseauJamaisLuPourUnAffichage(BaseBoites):
    """`_etat_secret` ne demande rien au trousseau ; en mode session il interroge le coffre (contrôle)."""

    def _afficher(self, moteur):
        s = self.faux()
        coffre = CoffreCompteur()
        coffre.moteur = moteur
        svc = self.services(sous=moteur, coffre=coffre)
        ident = svc.boite_creer(self.formulaire(s))['boite']['id']
        del coffre.appels[:]
        boites = svc.boites({})['boites']
        svc.boites({})
        etat = [b['mot_de_passe'] for b in boites if b['id'] == ident]
        return etat, list(coffre.appels)

    def test_trousseau_jamais_interroge_pour_afficher(self):
        etat, appels = self._afficher('trousseau-macos')
        self.assertEqual(etat, ['inconnu'])
        self.assertEqual(appels, [])

    def test_controle_positif_en_session_le_coffre_est_interroge(self):
        etat, appels = self._afficher('session')
        self.assertEqual(etat, ['present'])
        self.assertTrue(appels and all(a[0] == 'existe' for a in appels), appels)


class TestD16JournalWal(unittest.TestCase):
    """Base copiée « à chaud » (fichier principal + `-wal` + `-shm`), ligne testée écrite seulement dans le `-wal`."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(os.path.realpath(self.tmp.name))
        g = mock.patch.object(module_coffre.subprocess, 'run', side_effect=interdit)
        g.start()
        self.addCleanup(g.stop)

    def _base_crash(self, ecrire_dans_wal, avec_retire=False):
        base = self.d / 'source.sqlite'
        ids = [i for i in _ids_actuels() if i != 'microsoft_oauth'] + (['microsoft_oauth'] if avec_retire else [])
        schema = _schema_avec(self.d, 'schema-essai.sql', ids) if avec_retire else SCHEMA
        cx = stockage.ouvrir(base, schema, str(VERSION_CONTRAT))
        cx.execute("INSERT INTO boite (id, nom_affiche, adresse, connecteur, cree_le) VALUES "
                   "('b0','B','b0@exemple.invalid','imap_smtp','2026-12-08T12:00:00Z')")
        cx.commit()
        self.assertEqual(cx.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
        cx.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        cx.execute('PRAGMA wal_autocheckpoint = 0')
        ecrire_dans_wal(cx)
        cx.commit()
        crash = self.d / 'donnees'
        crash.mkdir(mode=0o700)
        for s in ('', '-wal', '-shm'):
            shutil.copyfile(str(base) + s, str(crash / ('luz-mail.sqlite' + s)))
        cx.close()
        cible = crash / 'luz-mail.sqlite'
        self.assertGreater(os.path.getsize(str(cible) + '-wal'), 0)           # la ligne est bien dans le -wal
        return cible

    @staticmethod
    def _etat(dossier):
        return sorted((p.name, _sha(p)) for p in Path(dossier).iterdir())

    def _refusee_sans_rien_modifier(self, base):
        avant = self._etat(base.parent)
        with self.assertRaises(stockage.ErreurVersion) as e:
            Services(base, self.d / 'journal', coffre=CoffreSession())
        self.assertEqual(self._etat(base.parent), avant)      # noms + sha256 : base, -wal, -shm, aucun reste
        return str(e.exception)

    def test_type_retire_seulement_dans_le_wal_refuse(self):
        def ecrire(cx):
            cx.execute("INSERT INTO boite_imap (boite_id, prereglage, hote, port, identifiant, tls) VALUES "
                       "('b0','microsoft_oauth','imap.exemple.invalid',993,'b0@exemple.invalid','implicite')")
        message = self._refusee_sans_rien_modifier(self._base_crash(ecrire, avec_retire=True))
        self.assertEqual(message, module_services.MESSAGE_TYPE_RETIRE)

    def test_version_future_seulement_dans_le_wal_refusee(self):
        def ecrire(cx):
            cx.execute("UPDATE meta SET valeur = ? WHERE cle = 'version_contrat'", (str(VERSION_CONTRAT) + '9',))
        self.assertIn('version_contrat', self._refusee_sans_rien_modifier(self._base_crash(ecrire)))

    def test_controle_positif_ligne_valide_dans_le_wal_s_ouvre(self):
        def ecrire(cx):
            cx.execute("INSERT INTO boite_imap (boite_id, prereglage, hote, port, identifiant, tls) VALUES "
                       "('b0','imap_generique','imap.exemple.invalid',993,'b0@exemple.invalid','implicite')")
        base = self._base_crash(ecrire)
        s = Services(base, self.d / 'journal', coffre=CoffreSession())
        try:
            self.assertEqual(s.cx.execute('SELECT boite_id, prereglage FROM boite_imap').fetchall(),
                             [('b0', 'imap_generique')])
        finally:
            s.fermer()
        self.assertEqual([p.name for p in base.parent.iterdir() if p.name.startswith('.verification-wal-')], [])


if __name__ == '__main__':
    unittest.main()
