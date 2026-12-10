# SPDX-License-Identifier: MIT
"""Conditions de publication P1 à P3. Contre le FAUX serveur de `tests/imap/` seulement (127.0.0.1,
TLS réel, certificat jetable, mot de passe fictif) ; sa conformité à un vrai serveur reste ⚪ (forme de la réponse à
`UID FETCH … (X-GM-LABELS)` comprise). Contrats : `contrats/connecteur-boite.md`,
`contrats/http-routes.md` (`/api/corbeille/apercu`, « P1 »)."""
from __future__ import annotations

import re
import types
import unittest
from pathlib import Path

from mail.connecteur import ActionRefusee, Dossier
from mail.connecteurs import imap_smtp
from socle.http_local import ErreurHTTP
from tests.imap import faux_imap as fx
from tests.imap.test_imap import message
from tests.libelles.test_report_en_libelles import gestes_interdits
from tests.imap.test_releve_et_dossiers_existants import Banc, suppressions

RACINE = Path(__file__).resolve().parents[2]


def poses(s, depuis=0):
    """Commandes qui CHANGENT un libellé (STORE ±X-GM-LABELS)."""
    return [l for l in s.commandes[depuis:] if re.search(r'\bSTORE\b.*X-GM-LABELS', l, re.I)]


def lectures(s, depuis=0):
    return [l for l in s.commandes[depuis:] if re.search(r'\bFETCH\b.*X-GM-LABELS', l, re.I)]


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestLibellePreexistant(Banc):
    def serveur(self, n=2, **k):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, libelles=True, **k)
        self.a_fermer.append(s.arreter)
        for i in range(1, n + 1):
            s.boites['INBOX'].ajouter(message(i))
        return s

    def etiqueter(self, svc, nom):
        ids = sorted(v['id'] for v in svc._vues())
        g = svc.groupe_apercu({'messages': ids, 'action': 'etiqueter', 'etiquette': nom})
        return g, svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])

    def annuler(self, svc, passe):
        a = svc.tri_apercu_annulation({}, id=passe)
        return svc.tri_annuler({'jeton': a['jeton']}, id=passe)

    def journal(self, svc):
        return ''.join(p.read_text(encoding='utf-8') for p in Path(svc.dossier_journal).rglob('*') if p.is_file())

    def test_tri_libelle_deja_present_ni_pose_ni_retire(self):
        s = self.serveur()
        s.boites['INBOX'].libelles[1] = {'Projets', '\\Inbox'}          # posé AVANT le tri, hors Luz Mail
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        d, c0 = len(s.commandes), s.connexions
        g, r = self.etiqueter(svc, 'Projets')
        self.assertEqual((r['appliquees'], r['conflits'], r['echecs']), (2, [], []))
        self.assertEqual(s.connexions - c0, 1, 'une connexion par passe, lecture comprise')
        self.assertEqual(len(lectures(s, d)), 3, 'état d’avant lu deux fois, relu une fois après la pose')
        self.assertEqual([re.sub(r'^\S+ ', '', l) for l in poses(s, d)], ['UID STORE 2 +X-GM-LABELS (Projets)'])
        self.assertEqual(svc.cx.execute('SELECT rang, libelle FROM operation WHERE passe_id = ? ORDER BY rang',
                                        (g['passe'],)).fetchall(), [(1, 0), (2, 1)])
        self.assertIn('libelle_deja_present', self.journal(svc))
        d = len(s.commandes)
        r = self.annuler(svc, g['passe'])
        self.assertEqual((r['annulees'], r['conflits']), (2, []))
        self.assertEqual([re.sub(r'^\S+ ', '', l) for l in poses(s, d)], ['UID STORE 2 -X-GM-LABELS (Projets)'])
        self.assertEqual(s.boites['INBOX'].libelles, {1: {'Projets', '\\Inbox'}, 2: set()})
        self.assertEqual((suppressions(s), gestes_interdits(s)), ([], []))

    def test_casse_differente_compte_comme_present(self):
        s = self.serveur(n=1)
        s.boites['INBOX'].libelles[1] = {'projets'}
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        d = len(s.commandes)
        g, r = self.etiqueter(svc, 'Projets')
        self.assertEqual(r['appliquees'], 1)
        self.assertEqual(poses(s, d), [])
        self.annuler(svc, g['passe'])
        self.assertEqual(poses(s, d), [])
        self.assertEqual(s.boites['INBOX'].libelles, {1: {'projets'}})

    def test_lecture_en_echec_rien_n_est_pose(self):
        s = self.serveur(libelles_illisibles=True)
        svc = self.services(s, releve=True)
        svc.boite_libelles({'actif': True}, id='essai')
        d = len(s.commandes)
        _g, r = self.etiqueter(svc, 'Projets')
        self.assertEqual((r['appliquees'], len(r['echecs'])), (0, 2))
        self.assertEqual({e['motif'] for e in r['echecs']}, {'action_refusee'})
        self.assertEqual(poses(s, d), [])
        self.assertEqual(len(lectures(s, d)), 2)
        self.assertEqual({v['id']: v['etiquettes'] for v in svc._vues()}, {v['id']: [] for v in svc._vues()})

    def test_reporter_maintenant_libelle_deja_present(self):
        s = self.serveur()
        svc = self.services(s, releve=True)
        self.etiqueter(svc, 'Projets')                                   # réglage éteint : local seulement
        s.boites['INBOX'].libelles[2] = {'Projets'}
        svc.boite_libelles({'actif': True}, id='essai')
        a = svc.boite_libelles_reporter({}, id='essai')
        d = len(s.commandes)
        r = svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte']}, id=a['passe'])
        self.assertEqual((r['appliquees'], r['conflits'], r['echecs']), (2, [], []))
        self.assertEqual([re.sub(r'^\S+ ', '', l) for l in poses(s, d)], ['UID STORE 1 +X-GM-LABELS (Projets)'])
        d = len(s.commandes)
        self.annuler(svc, a['passe'])
        self.assertEqual([re.sub(r'^\S+ ', '', l) for l in poses(s, d)], ['UID STORE 1 -X-GM-LABELS (Projets)'])
        self.assertEqual(s.boites['INBOX'].libelles, {1: set(), 2: {'Projets'}})

    def test_reporter_maintenant_lecture_en_echec(self):
        s = self.serveur(libelles_illisibles=True)
        svc = self.services(s, releve=True)
        self.etiqueter(svc, 'Projets')
        svc.boite_libelles({'actif': True}, id='essai')
        a = svc.boite_libelles_reporter({}, id='essai')
        d = len(s.commandes)
        r = svc.tri_appliquer({'jeton': a['jeton'], 'empreinte': a['empreinte']}, id=a['passe'])
        self.assertEqual((r['appliquees'], len(r['echecs'])), (0, 2))
        self.assertEqual(poses(s, d), [])


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestP2ApercuCorbeille(Banc):
    def serveur(self, corbeille, **k):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, **k)
        self.a_fermer.append(s.arreter)
        for i in (1, 2):
            s.boites['INBOX'].ajouter(message(i))
        s.boites[corbeille[0]] = fx.Boite(uidvalidity=13, attributs=list(corbeille[1]))
        return s

    def id_de(self, svc, n):
        return next(v['id'] for v in svc._vues() if v['_message_id'] == '<m%d@exemple.invalid>' % n)

    def test_corbeille_devinee_par_le_nom_refusee_a_l_apercu(self):
        s = self.serveur(('Trash', []))
        svc = self.services(s, releve=True)
        jetons = svc.cx.execute('SELECT count(*) FROM jeton_action').fetchone()[0]
        d = len(s.commandes)
        with self.assertRaises(ErreurHTTP) as e:
            svc.corbeille_apercu({'messages': [self.id_de(svc, 1)]})
        self.assertEqual((e.exception.statut, e.exception.code), (409, 'pas_de_corbeille'))
        self.assertEqual(svc.cx.execute('SELECT count(*) FROM jeton_action').fetchone()[0], jetons, '0 jeton émis')
        self.assertEqual(s.commandes[d:], [], '0 commande')
        self.assertEqual(len(s.boites['Trash'].messages), 0)

    def test_corbeille_annoncee_phrase_nomme_la_cible(self):
        s = self.serveur(('Corbeille', ['\\Trash']))
        svc = self.services(s, releve=True)
        a = svc.corbeille_apercu({'messages': [self.id_de(svc, 1)]})
        self.assertTrue(a['jeton'])
        self.assertIn('« Corbeille »', a['phrase'])

    # Seconde barrière, au connecteur (le service écarte le cas avant, `_dans_corbeille`)
    def test_connecteur_refuse_un_message_deja_dans_la_corbeille(self):
        s = self.serveur(('Corbeille', ['\\Trash']))
        s.boites['Corbeille'].ajouter(message(3))
        svc = self.services(s, releve=True)
        c = svc.connecteurs['essai']
        d = len(s.commandes)
        with self.assertRaises(ActionRefusee) as e:
            c.corbeille({'dossier': 'Corbeille', 'uid': 1}, 'jeton-de-test', svc._contexte(
                'essai', {'uidvalidity_attendue': {'Corbeille': s.boites['Corbeille'].uidvalidity}}))
        self.assertIn('déjà dans la corbeille', str(e.exception))
        self.assertFalse([l for l in s.commandes[d:] if re.search(r'\bMOVE\b', l, re.I)])
        self.assertEqual(len(s.boites['Corbeille'].messages), 1)


class FauxConn:
    def __init__(self, copyuid=None):
        self.capabilities = ('IMAP4rev1', 'MOVE')
        self.untagged_responses = {} if copyuid is None else {'COPYUID': [copyuid]}
        self.envoyees = []

    def uid(self, *args):
        self.envoyees.append(args)
        return 'OK', [b'']


class TestP3MutantsSurvivants(unittest.TestCase):
    """COPYUID d'une commande PRÉCÉDENTE jamais pris pour celui du MOVE ; et retiré après lecture."""

    def faux_connecteur(self):
        return types.SimpleNamespace(_lister=lambda conn, avec_statut=False: [(Dossier('Corbeille'), [])],
                                     _copyuid=imap_smtp.ImapSmtp._copyuid)

    def test_copyuid_perime_ignore_au_move(self):
        conn = FauxConn(copyuid=b'9 1 50')              # reste d'une commande d'avant, même UID source
        rendu = imap_smtp.ImapSmtp._deplacer(self.faux_connecteur(), conn, 1, 'Corbeille')
        self.assertEqual(rendu, (None, None))
        self.assertEqual([a[0] for a in conn.envoyees], ['MOVE'])

    def test_copyuid_retire_apres_lecture(self):
        conn = FauxConn(copyuid=b'9 1 50')
        self.assertEqual(imap_smtp.ImapSmtp._copyuid(conn, 1), (50, 9))
        self.assertNotIn('COPYUID', conn.untagged_responses)


class TestP3FiltreSuppressions(unittest.TestCase):
    def test_filtre_voit_delete_et_rename(self):
        visees = ['a1 DELETE "Projets"', 'a2 RENAME "A" "B"', 'a3 UID STORE 1 +FLAGS.SILENT (\\Deleted)', 'a4 EXPUNGE',
                  'a5 CLOSE', 'a6 UID EXPUNGE 1']
        neutres = ['a7 LIST "" "*"', 'a8 UID FETCH 1 (X-GM-LABELS)', 'a9 SELECT "DELETE-moi"', 'b1 UID MOVE 1 "Trash"']
        self.assertEqual(suppressions(types.SimpleNamespace(commandes=visees + neutres)), visees)


class TestP3Textes(unittest.TestCase):
    FAUSSES = ('chaque opération ouvre encore sa propre connexion', 'le bouton refuse',
               'sont signalées en échec', 'ouvre encore SA connexion', 'c\'est dit dans le texte')

    def test_phrases_fausses_absentes(self):
        for nom in ('README.md', 'ESSAYER.md', 'mail/web/app.js', 'contrats/http-routes.md'):
            t = (RACINE / nom).read_text(encoding='utf-8')
            for f in self.FAUSSES:
                self.assertNotIn(f, t, '%s : %s' % (nom, f))

    def test_mention_outlook_dans_l_aide_generique(self):
        t = (RACINE / 'mail/web/app.js').read_text(encoding='utf-8')
        bloc = re.search(r'const AIDE_COURTE = \{(.*?)\n\};', t, re.S).group(1)
        brut = re.search(r"imap_generique: ((?:(?:tx\()?'[^']*'\)?\s*\+?\s*)+),", bloc).group(1)
        generique = ''.join(re.findall(r"'([^']*)'", brut))
        self.assertIn('Outlook, Hotmail, Live : non pris en charge par cette version', generique)

    def test_erreurs_sans_cle_en_double_et_corbeille_a_sa_phrase(self):
        t = (RACINE / 'mail/web/app.js').read_text(encoding='utf-8')
        bloc = re.search(r'const ERREURS = \{(.*?)\n\};', t, re.S).group(1)
        cles = re.findall(r'^\s+([a-z_]+):', bloc, re.M)
        self.assertEqual(len(cles), len(set(cles)), sorted(c for c in cles if cles.count(c) > 1))
        self.assertIn('corbeille_perimee', cles)
        perime = re.search(r"\n\s+apercu_perime: '([^']*)'", bloc).group(1)
        corbeille = re.search(r"\n\s+corbeille_perimee: '([^']*)'", bloc).group(1)
        self.assertIn('rien n’est parti', perime)
        self.assertIn('rien n’est déplacé', corbeille)
        self.assertRegex(t, r"e\.code === 'apercu_perime'\) throw new ErreurApi\('corbeille_perimee'")


if __name__ == '__main__':
    unittest.main()
