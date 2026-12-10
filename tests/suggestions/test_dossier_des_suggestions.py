# SPDX-License-Identifier: MIT
"""Dossier « Suggestions de suppression » : Luz Mail ne supprime JAMAIS ; elle range, l'utilisateur
supprime lui-même dans sa messagerie. Contrat : `contrats/connecteur-boite.md` § « Dossier Suggestions de suppression ».
Contre le FAUX serveur de `tests/imap/` (127.0.0.1, TLS réel, certificat jetable, mot de passe fictif).
LIMITE (dite) : le faux serveur ne modélise pas les libellés de Gmail (⚪ effet réel à vérifier sur la vraie boîte)."""
from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from mail import regles
from mail.lancer import assembler
from mail.prise_ia import Refus, ParametresInvalides
from tests.imap import faux_imap as fx
from tests.imap.test_imap import message
from tests.prise_ia.base import NEUTRE, BaseDemo

HOTE = '127.0.0.1'
NOM = 'Suggestions de suppression'
TOUS = '[Gmail]/Tous les messages'


def suppressions(s):
    """Commandes capables de supprimer, comptées sur le journal du faux serveur (toutes les lignes reçues)."""
    return [c for c in s.commandes
            if re.search(r'^\S+ (UID )?(EXPUNGE|CLOSE)\b', c, re.I) or re.search(r'STORE\b.*\\Deleted', c, re.I)]


def comptes(s):
    return {n: len(b.messages) for n, b in s.boites.items()}


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestSuggestionsImap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_cert = fx.DossierTemporaire()
        cls.cert, cls.cle = fx.fabriquer_certificat(cls.tmp_cert.chemin, 'serveur')

    @classmethod
    def tearDownClass(cls):
        cls.tmp_cert.retirer()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.a_fermer = []

    def tearDown(self):
        for f in reversed(self.a_fermer):
            try:
                f()
            except Exception:  # noqa: BLE001
                pass
        self.tmp.cleanup()

    def serveur(self, gmail=False, existant=None):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, copyuid=True)
        self.a_fermer.append(s.arreter)
        s.boites['INBOX'].ajouter(message(1))
        s.boites['INBOX'].ajouter(message(2))
        s.boites['Corbeille'] = fx.Boite(uidvalidity=5, attributs=['\\Trash'])
        if gmail:
            s.boites[TOUS] = fx.Boite(uidvalidity=11, attributs=['\\All'])
            s.boites[TOUS].ajouter(message(1))
            s.boites[TOUS].ajouter(message(2))
            s.boites[TOUS].ajouter(message(3))          # m3 : seulement dans « Tous »
        if existant is not None:
            s.boites[NOM] = fx.Boite(uidvalidity=40, attributs=existant)
        return s

    def services(self, s, sous='donnees', corbeille=None):
        desc = {'id': 'essai', 'nom_affiche': 'Essai', 'adresse': 'moi@exemple.invalid', 'hote': HOTE, 'port': s.port,
                'identifiant': fx.IDENTIFIANT, 'tls': 'implicite', 'fichier_ca': self.cert, 'delai_s': 5}
        if corbeille:
            desc['dossier_corbeille'] = corbeille
        serveur, svc = assembler(Path(self.tmp.name, sous), boites_imap=[desc],
                                 secrets={'essai': lambda: fx.MOT_DE_PASSE})
        self.a_fermer += [serveur.server_close, svc.fermer]
        svc.releve({})
        return svc

    @staticmethod
    def ident(svc, n):
        return next(v['id'] for v in svc._vues() if v['_message_id'] == '<m%d@exemple.invalid>' % n)

    @staticmethod
    def dossier(svc, n):
        return next(v['dossier'] for v in svc._vues() if v['_message_id'] == '<m%d@exemple.invalid>' % n)

    def groupe(self, svc, action, *ids):
        a = svc.groupe_apercu({'messages': list(ids), 'action': action})
        return a, svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte']}, id=a['passe'])

    def annuler(self, svc, passe):
        a = svc.tri_apercu_annulation({}, id=passe)
        return svc.tri_annuler({'jeton': a['jeton']}, id=passe)

    @staticmethod
    def lignes(s, depuis, motif=r' (UID (MOVE|COPY)|CREATE) '):
        return [c.split(' ', 1)[1] for c in s.commandes[depuis:] if re.search(motif, c)]

    # --- 1 ------------------------------------------------------------------------------------------------------
    def test_create_une_seule_fois_nom_octet_pour_octet(self):
        s = self.serveur()
        svc = self.services(s)
        a = svc.groupe_apercu({'messages': [self.ident(svc, 1)], 'action': 'suggerer_suppression'})
        self.assertEqual([o['action'] for o in a['operations']], ['deplacer'])
        self.assertEqual(a['operations'][0]['parametres'], {'dossier': NOM})
        self.assertNotIn('CREATE', s.verbes())                                  # l'aperçu ne crée rien
        svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte']}, id=a['passe'])
        self.groupe(svc, 'suggerer_suppression', self.ident(svc, 2))
        creations = [c for c in s.commandes if c.split(' ')[1:2] == ['CREATE']]
        self.assertEqual(len(creations), 1, creations)
        self.assertEqual(creations[0].split(' ', 1)[1].encode('utf-8'), b'CREATE "Suggestions de suppression"')
        self.assertEqual(len(s.boites[NOM].messages), 2)
        self.assertNotIn('/', NOM)                                              # racine : ni corbeille, ni sous elle
        self.assertEqual(len(s.boites['Corbeille'].messages), 0)
        self.assertEqual(suppressions(s), [])

    def test_dossier_existant_aucun_create(self):
        # EXIGENCE CHANGÉE — un dossier préexistant n'est utilisé qu'après
        # confirmation (`adopter_dossier_suggestions`) ; sans elle, rien ne bouge. Toujours aucun CREATE.
        s = self.serveur(existant=['\\HasNoChildren'])
        svc = self.services(s)
        _a, r = self.groupe(svc, 'suggerer_suppression', self.ident(svc, 1))
        self.assertEqual([e['motif'] for e in r['echecs']], ['dossier_suggestions_preexistant'])
        self.assertEqual(len(s.boites[NOM].messages), 0)
        a = svc.groupe_apercu({'messages': [self.ident(svc, 1)], 'action': 'suggerer_suppression'})
        svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte'], 'adopter_dossier_suggestions': True},
                          id=a['passe'])
        self.assertNotIn('CREATE', s.verbes())
        self.assertEqual(len(s.boites[NOM].messages), 1)

    def test_create_refuse_rien_ne_bouge(self):
        s = self.serveur()
        s.create_refuse = True
        svc = self.services(s)
        _a, r = self.groupe(svc, 'suggerer_suppression', self.ident(svc, 1))
        self.assertEqual(self.dossier(svc, 1), 'INBOX')
        self.assertEqual(len(s.boites['INBOX'].messages), 2)
        self.assertEqual(self.lignes(s, 0, r' UID (MOVE|COPY) '), [])

    # --- 2 ------------------------------------------------------------------------------------------------------
    def test_reception_aller_retour(self):
        s = self.serveur()
        svc = self.services(s)
        avant_comptes = comptes(s)
        i = len(s.commandes)
        a, _r = self.groupe(svc, 'suggerer_suppression', self.ident(svc, 1))
        aller = self.lignes(s, i)
        self.assertEqual(aller, ['CREATE "%s"' % NOM, 'UID MOVE 1 "%s"' % NOM])
        self.assertEqual(self.dossier(svc, 1), NOM)
        i = len(s.commandes)
        bilan = self.annuler(svc, a['passe'])
        self.assertEqual((bilan['annulees'], bilan['conflits']), (1, []))
        retour = self.lignes(s, i)
        self.assertEqual(retour, ['UID MOVE 1 "INBOX"'])
        self.assertEqual(self.dossier(svc, 1), 'INBOX')
        apres = comptes(s)
        self.assertEqual(apres.pop(NOM), 0)                                     # dossier créé, vide au retour
        self.assertEqual(apres, avant_comptes)
        self.assertEqual(suppressions(s), [])
        self.assertTrue(s.commandes)                                            # le journal a bien été lu

    def test_facon_gmail_message_aussi_dans_tous(self):
        s = self.serveur(gmail=True)
        svc = self.services(s)
        self.assertEqual(self.dossier(svc, 1), 'INBOX')
        avant_comptes = comptes(s)
        i = len(s.commandes)
        a, _r = self.groupe(svc, 'suggerer_suppression', self.ident(svc, 1))
        self.assertEqual(self.lignes(s, i), ['CREATE "%s"' % NOM, 'UID MOVE 1 "%s"' % NOM])
        i = len(s.commandes)
        self.annuler(svc, a['passe'])
        self.assertEqual(self.lignes(s, i), ['UID MOVE 1 "INBOX"'])
        apres = comptes(s)
        self.assertEqual(apres.pop(NOM), 0)
        self.assertEqual(apres, avant_comptes)
        self.assertEqual(suppressions(s), [])

    def test_facon_gmail_depuis_tous_copie(self):
        s = self.serveur(gmail=True)
        svc = self.services(s)
        self.assertEqual(self.dossier(svc, 3), TOUS)
        dans_tous = len(s.boites[TOUS].messages)
        i = len(s.commandes)
        a, _r = self.groupe(svc, 'suggerer_suppression', self.ident(svc, 3))
        aller = self.lignes(s, i)
        self.assertEqual(aller[0], 'CREATE "%s"' % NOM)
        self.assertTrue(aller[1].startswith('UID COPY 3 ') and aller[1].endswith('"%s"' % NOM), aller)
        self.assertEqual(len(s.boites[TOUS].messages), dans_tous)               # rien retiré de « Tous »
        i = len(s.commandes)
        self.annuler(svc, a['passe'])
        retour = self.lignes(s, i)
        self.assertEqual(retour, ['UID MOVE 1 "%s"' % TOUS])
        self.assertEqual(len(s.boites[NOM].messages), 0)
        # LIMITE dite : le faux serveur ajoute une 2ᵉ copie dans « Tous » (il ne modélise pas les libellés) ; chez
        # Gmail, c'est le même message (⚪ à vérifier sur la vraie boîte).
        self.assertEqual(len(s.boites[TOUS].messages), dans_tous + 1)
        self.assertEqual(suppressions(s), [])

    def test_remettre_en_place_ramene_a_l_origine(self):
        s = self.serveur()
        svc = self.services(s)
        self.groupe(svc, 'suggerer_suppression', self.ident(svc, 2))
        i = len(s.commandes)
        a, _r = self.groupe(svc, 'remettre_en_place', self.ident(svc, 2), self.ident(svc, 1))
        self.assertEqual(len(a['operations']), 1)                               # m1 n'est pas dans le dossier
        self.assertEqual(self.lignes(s, i), ['UID MOVE 1 "INBOX"'])
        self.assertEqual(self.dossier(svc, 2), 'INBOX')
        self.assertEqual(suppressions(s), [])

    # --- 3 -------------------------------------------------------------------------------------------------
    def test_dossier_de_ce_nom_marque_corbeille_refuse(self):
        for sous, existant, corbeille in (('a', ['\\Trash'], None), ('b', ['\\Junk'], None), ('c', [], NOM)):
            with self.subTest(sous=sous):
                s = self.serveur(existant=existant)
                svc = self.services(s, sous=sous, corbeille=corbeille)
                i = len(s.commandes)
                self.groupe(svc, 'suggerer_suppression', self.ident(svc, 1))
                self.assertEqual(self.lignes(s, i), [])                         # ni CREATE, ni MOVE
                self.assertEqual(self.dossier(svc, 1), 'INBOX')

    def test_service_refuse_avant_toute_connexion(self):
        s = self.serveur()
        svc = self.services(s)
        svc.cx.execute("INSERT INTO dossier (boite_id, nom, role) VALUES ('essai', ?, 'corbeille')", (NOM,))
        i = len(s.commandes)
        self.groupe(svc, 'suggerer_suppression', self.ident(svc, 1))
        self.assertEqual(s.commandes[i:], [])                                   # refus du service, 0 commande
        self.assertEqual(self.dossier(svc, 1), 'INBOX')

    def test_regle_deplacer_vers_corbeille_toujours_refusee(self):
        d = {'format': 1, 'nom': 'x', 'si': {'champ': 'objet', 'op': 'contient', 'valeur': 'a'},
             'alors': [{'action': 'deplacer', 'dossier': 'Corbeille'}]}
        self.assertTrue(regles.valider(d))
        d['alors'] = [{'action': 'suggerer_suppression'}]
        self.assertEqual(regles.valider(d), [])


class TestSuggestionsDemo(BaseDemo):
    def test_regle_nait_inactive_et_passe_par_l_apercu(self):
        d = {'format': 1, 'nom': 'Lettres', 'si': {'champ': 'objet', 'op': 'contient', 'valeur': 'e'},
             'alors': [{'action': 'suggerer_suppression'}]}
        r = self.services.regle_creer({'definition': d})['regle']
        self.assertEqual(r['statut'], 'inactive')
        self.assertFalse(any(v['dossier'] == NOM for v in self.services._vues()))

    def test_assistant_propose_jamais_n_applique(self):
        avant = {v['id']: v['dossier'] for v in self.services._vues()}
        p = self.outils.appeler('proposer_tri', {'operations': [{'message_id': NEUTRE,
                                                                  'action': 'suggerer_suppression'}]})
        self.assertTrue(p['proposition'])
        self.assertEqual({v['id']: v['dossier'] for v in self.services._vues()}, avant)   # rien appliqué
        with self.assertRaises((Refus, ParametresInvalides)):
            self.outils.appeler('proposer_tri', {'operations': [{'message_id': NEUTRE,
                                                                  'action': 'remettre_en_place'}]})
        apercu = self.services.assistant_accepter({}, id=p['proposition'])               # clic de l'utilisateur
        self.assertEqual([(o['action'], o['parametres']) for o in apercu['operations']], [('deplacer', {'dossier': NOM})])
        self.services.tri_appliquer({'jeton': apercu['jeton'], 'empreinte': apercu['empreinte']}, id=apercu['passe'])
        self.assertEqual(next(v['dossier'] for v in self.services._vues() if v['id'] == NEUTRE), NOM)

    def test_contenu_d_un_mail_ne_declenche_rien(self):
        passes = self.services.cx.execute('SELECT count(*) FROM passe_tri').fetchone()[0]
        self.services.releve({})
        self.assertEqual(self.services.cx.execute('SELECT count(*) FROM passe_tri').fetchone()[0], passes)
        self.assertFalse(any(v['dossier'] == NOM for v in self.services._vues()))


if __name__ == '__main__':
    unittest.main()


class TestEcranSuggestions(unittest.TestCase):
    WEB = Path(__file__).resolve().parents[2] / 'mail' / 'web'

    def test_page_constante_textes_et_aucun_bouton_supprimer(self):
        js = (self.WEB / 'app.js').read_text(encoding='utf-8')
        html = (self.WEB / 'index.html').read_text(encoding='utf-8')
        self.assertEqual(regles.DOSSIERS_SUGGESTIONS, ('Suggestions de suppression', 'Deletion suggestions'))
        self.assertIn("const DOSSIERS_SUGGESTIONS = ['%s', '%s'];" % regles.DOSSIERS_SUGGESTIONS, js)
        self.assertIn('Luz Mail ne supprime rien : pour supprimer ces messages, videz ce dossier dans votre messagerie '
                      'habituelle.', html)
        self.assertIn('<option value="suggerer_suppression">proposer à la suppression, dans le dossier Suggestions '
                      'de suppression</option>', html)
        for i in ('groupe-suggerer', 'groupe-remettre', 'lecteur-suggerer', 'lecteur-remettre', 'bandeau-suggestions'):
            self.assertEqual(html.count('id="%s"' % i), 1, i)
        self.assertNotIn("dataset.message = m.id;\n      r.id", js)                 # bouton par ligne : pas d'id
        self.assertIsNone(re.search(r'>\s*(Supprimer|Vider)[^<]*<', html))       # ni « Supprimer » ni « Vider »
