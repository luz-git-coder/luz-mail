# SPDX-License-Identifier: MIT
"""Préréglages des fournisseurs de mail (contrat `contrats/connecteur-boite.md` § Préréglages).

1. Rapprochement : chaque valeur de `PREREGLAGES` est retrouvée dans SA colonne de la ligne du fournisseur du relevé
   `contrats/prereglages-sources.md` (hôte et port IMAP dans la colonne IMAP, SMTP dans la
   colonne SMTP, cellules « lu », URL d'aide dans la colonne Source). Relevé absent = ÉCHEC (jamais un saut).
2. Liste fermée : exactement les 12 fournisseurs visés ; aucun « à ne pas proposer » (par id ET par hôte).
3. Base : le CHECK de `schema.sql` = les ids de `PREREGLAGES` ; une base migrée sans les fournisseurs est
   recréée, lignes identiques, relance sans effet.
4. Serveur : nom d'utilisateur rempli selon la règle lue ; identifiant d'envoi d'iCloud = adresse entière.
5. Page : parcours Node `parcours.cjs prereglages` (Gmail, iCloud, Orange) contre le vrai serveur de démonstration."""
from __future__ import annotations

import re
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mail.connecteurs import imap_smtp
from mail.gestion_boites import GestionBoites
from mail.services import SCHEMA, migrer_prereglage
from socle import stockage
from socle.http_local import ErreurHTTP

RACINE = Path(__file__).resolve().parents[2]
RELEVE = RACINE / 'contrats' / 'prereglages-sources.md'
LIGNES = {'fastmail': 'Fastmail', 'free': 'Free', 'gandi': 'Gandi', 'gmail': 'Gmail', 'gmx': 'GMX',
          'icloud': 'iCloud Mail', 'infomaniak': 'Infomaniak', 'laposte': 'La Poste', 'orange': 'Orange',
          'ovh_mx_plan': 'OVHcloud (MX Plan)', 'yahoo': 'Yahoo Mail', 'zoho': 'Zoho Mail'}
HORS_FOURNISSEURS = {'imap_generique', 'proton_bridge'}
INTERDITS = re.compile(r'aol|sfr|bbox|bouygues|zoho\.eu|exchange|e-?mail ?pro', re.I)


def lignes_du_releve():
    texte = RELEVE.read_text(encoding='utf-8')          # absent = FileNotFoundError = échec voulu
    table = texte.split('## 1. Table', 1)[1].split('## 2.', 1)[0]
    rendu = {}
    for l in table.splitlines():
        m = re.match(r'\|\s*\*\*(.+?)\*\*\s*\|', l)
        if m:
            rendu[m.group(1)] = [c.strip() for c in l.split('|')[1:-1]]
    return rendu


def fournisseurs():
    return {n: v for n, v in imap_smtp.PREREGLAGES.items() if n not in HORS_FOURNISSEURS}


def ecarts(preregs, releve):
    """Liste des écarts table / relevé (vide = rapprochement vert). Rejouée sur des tables piégées (mutants)."""
    e = []
    for n, v in preregs.items():
        if n not in LIGNES or LIGNES[n] not in releve:
            e.append('%s : aucune ligne du relevé' % n)
            continue
        nom, c_imap, c_smtp, c_ident, c_mdp, _limites, c_source = releve[LIGNES[n]]
        port = re.compile(r'(?<!\d)%d(?!\d)')
        if not c_imap.startswith('lu') or v['hote'] not in c_imap or not re.search(port.pattern % v['port'], c_imap):
            e.append('%s : IMAP %s:%s absent de la colonne IMAP' % (n, v['hote'], v['port']))
        if not re.search(r'SSL|TLS', c_imap) or v['tls'] != 'implicite':
            e.append('%s : chiffrement IMAP' % n)
        h, p = v['smtp']
        if not c_smtp.startswith('lu') or h not in c_smtp or not re.search(port.pattern % p, c_smtp):
            e.append('%s : SMTP %s:%s absent de la colonne SMTP' % (n, h, p))
        regle = v['identifiant']
        if regle in ('adresse', 'partie_locale') and not c_ident.startswith('lu'):
            e.append('%s : règle d’identifiant sans cellule « lu »' % n)
        if regle == 'a_saisir' and c_ident.startswith('lu'):
            e.append('%s : identifiant lu mais laissé à saisir' % n)
        if regle == 'partie_locale' and 'et non johnappleseed@icloud.com' not in c_ident:
            e.append('%s : partie locale non lue' % n)
        if v.get('identifiant_smtp') == 'adresse' and 'adresse e-mail Mail iCloud complète' not in c_ident:
            e.append('%s : identifiant d’envoi non lu' % n)
        if not c_mdp.startswith('lu'):
            e.append('%s : consigne de mot de passe sans cellule « lu »' % n)
        if not v['aide'].startswith('https://') or v['aide'].split('?')[0] not in c_source.replace('…', ''):
            e.append('%s : page d’aide absente de la colonne Source' % n)
        if v.get('lu_le') != '2026-12-08' or v.get('fichier_ca') is not None or v.get('fige') or v.get('auth'):
            e.append('%s : date, certificat, figé ou auth inattendu' % n)
        if INTERDITS.search(n + ' ' + v['hote'] + ' ' + h):
            e.append('%s : fournisseur à ne pas proposer' % n)
    return e


class TestRapprochement(unittest.TestCase):
    def test_chaque_valeur_dans_sa_colonne(self):
        self.assertEqual(ecarts(fournisseurs(), lignes_du_releve()), [])

    def test_controle_positif_mutants(self):
        """Le rapprochement mord : port changé, colonnes échangées, hôte non lu, règle inventée."""
        releve = lignes_du_releve()
        for nom, retouche in (('port IMAP Orange 993→465', lambda t: t['orange'].update(port=465)),
                              ('SMTP iCloud 587→465', lambda t: t['icloud'].update(smtp=('smtp.mail.me.com', 465))),
                              ('hôte Zoho UE', lambda t: t['zoho'].update(hote='imap.zoho.eu')),
                              ('règle inventée Gmail', lambda t: t['gmail'].update(identifiant='adresse')),
                              ('IMAP et SMTP échangés Orange', lambda t: t['orange'].update(
                                  hote='smtp.orange.fr', port=465, smtp=('imap.orange.fr', 993)))):
            t = {n: dict(v) for n, v in fournisseurs().items()}
            retouche(t)
            self.assertNotEqual(ecarts(t, releve), [], nom)

    def test_liste_fermee_et_interdits(self):
        self.assertEqual(set(fournisseurs()), set(LIGNES))
        self.assertEqual(len(LIGNES), 12)
        for n, v in imap_smtp.PREREGLAGES.items():
            textes = ' '.join(str(x) for x in (n, v['nom_affiche'], v['hote'], (v.get('smtp') or ('',))[0]))
            self.assertIsNone(INTERDITS.search(textes), n)
        t = dict(fournisseurs(), aol={'hote': 'imap.aol.com', 'port': 993, 'tls': 'implicite', 'smtp': ('smtp.aol.com', 465),
                                      'identifiant': 'adresse', 'aide': 'https://help.aol.com/', 'lu_le': '2026-12-08'})
        self.assertTrue(any(x.startswith('aol') for x in ecarts(t, lignes_du_releve())))   # contrôle positif
        self.assertNotIn('microsoft_oauth', imap_smtp.PREREGLAGES)          # connexion Microsoft retirée
        self.assertEqual(imap_smtp.PREREGLAGES['imap_generique']['nom_affiche'], 'Autre (IMAP)')


def _ids_check(sql):
    m = re.search(r'CHECK\s*\(\s*prereglage\s+IN\s*\(([^)]*)\)', sql)
    return set(re.findall(r"'([^']*)'", m.group(1)))


class TestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_check_egal_aux_prereglages(self):
        self.assertEqual(_ids_check(Path(SCHEMA).read_text(encoding='utf-8')), set(imap_smtp.PREREGLAGES))

    def test_base_b2_recreee_puis_stable(self):
        t = Path(SCHEMA).read_text(encoding='utf-8')
        ids = sorted(fournisseurs())
        neuf = "'imap_generique'," + ','.join("'%s'" % n for n in ids) + ",'proton_bridge')"
        self.assertEqual(t.count(neuf), 1)
        ancien = Path(self.tmp.name, 'schema-b2.sql')
        ancien.write_text(t.replace(neuf, "'imap_generique','proton_bridge','microsoft_oauth')"), encoding='utf-8')
        chemin = Path(self.tmp.name, 'base.sqlite')
        cx = stockage.ouvrir(chemin, ancien)
        cx.execute("INSERT INTO boite (id, nom_affiche, adresse, connecteur, cree_le) VALUES ('b0', 'B', 'a@b.invalid', "
                   "'imap_smtp', 'x')")
        cx.execute("INSERT INTO boite_imap (boite_id, prereglage, hote, port, identifiant, tls) VALUES "
                   "('b0', 'imap_generique', 'imap.exemple.invalid', 993, 'a@b.invalid', 'implicite')")
        with self.assertRaises(sqlite3.IntegrityError):                       # contrôle positif : base sans les fournisseurs
            cx.execute("UPDATE boite_imap SET prereglage = 'gmail' WHERE boite_id = 'b0'")
        avant = cx.execute('SELECT * FROM boite_imap').fetchall()
        cx.close()
        cx = stockage.ouvrir(chemin, SCHEMA)
        self.addCleanup(cx.close)
        self.assertTrue(migrer_prereglage(cx))
        self.assertEqual(cx.execute('SELECT * FROM boite_imap').fetchall(), avant)
        sql = cx.execute("SELECT sql FROM sqlite_master WHERE name='boite_imap'").fetchone()[0]
        self.assertEqual(_ids_check(sql), set(imap_smtp.PREREGLAGES))
        self.assertFalse(migrer_prereglage(cx))
        cx.execute("UPDATE boite_imap SET prereglage = 'gmail' WHERE boite_id = 'b0'")
        with self.assertRaises(sqlite3.IntegrityError):
            cx.execute("UPDATE boite_imap SET prereglage = 'aol' WHERE boite_id = 'b0'")


def _sans_reseau(*_a, **_k):
    raise AssertionError('connexion réseau tentée')


class TestServeur(unittest.TestCase):
    def setUp(self):
        self.g = GestionBoites.__new__(GestionBoites)       # _lire_formulaire n'utilise aucun état de l'instance
        for cible in ('socket.create_connection', 'socket.socket.connect'):
            p = mock.patch(cible, _sans_reseau)
            p.start()
            self.addCleanup(p.stop)

    def _lire(self, **champs):
        return self.g._lire_formulaire(dict({'adresse': 'essai@exemple.invalid', 'mot_de_passe': 'mdp-fictif'}, **champs))

    def test_identifiant_selon_la_regle(self):
        v, c, _ = self._lire(prereglage='icloud')
        self.assertEqual((v['identifiant'], c.reglage.hote, c.reglage.port), ('essai', 'imap.mail.me.com', 993))
        self.assertEqual(imap_smtp.identifiant_envoi(c.reglage, v['adresse']), 'essai@exemple.invalid')
        v, c, _ = self._lire(prereglage='orange')
        self.assertEqual(v['identifiant'], 'essai@exemple.invalid')
        self.assertEqual(imap_smtp.identifiant_envoi(c.reglage, v['adresse']), 'essai@exemple.invalid')
        v, c, _ = self._lire(prereglage='icloud', identifiant='autre-nom')            # saisi = gardé
        self.assertEqual(v['identifiant'], 'autre-nom')
        for pre in ('gmail', 'gmx', 'imap_generique'):                               # rien de déduit
            with self.assertRaises(ErreurHTTP) as e:
                self._lire(prereglage=pre, hote='imap.exemple.invalid')
            self.assertIn('identifiant', str(e.exception.args) + str(getattr(e.exception, 'detail', '')))
        v, c, _ = self._lire(prereglage='gmail', identifiant='essai@exemple.invalid', port=143, tls='starttls')
        self.assertEqual((c.reglage.port, c.reglage.tls), (143, 'starttls'))        # modifiable (non figé)


class TestTesterEnvoi(TestServeur):
    def test_tester_envoi_boite_enregistree_icloud(self):
        """« Tester l'envoi » d'une boîte ENREGISTRÉE ({id} seul) : iCloud s'identifie avec l'adresse entière."""
        v, c, _ = self._lire(prereglage='icloud')
        g = self.g
        g.cx = sqlite3.connect(':memory:')
        self.addCleanup(g.cx.close)
        g.cx.execute('CREATE TABLE boite (id TEXT, hote_smtp TEXT, port_smtp INTEGER, adresse TEXT)')
        g.cx.execute("INSERT INTO boite VALUES ('b1', 'smtp.mail.me.com', 587, 'essai@exemple.invalid')")
        g._du_coffre, g.connecteurs, g._secrets = {'b1'}, {'b1': c}, {'b1': lambda: 'mdp-fictif'}
        vus = []
        with mock.patch.object(GestionBoites, '_etat_secret', lambda s, i: 'present'), \
                mock.patch('mail.connecteurs.envoi_smtp.tester', lambda *a, **k: vus.append(a[3])):
            g.boite_tester({'id': 'b1', 'envoi': True})
        self.assertEqual(vus, ['essai@exemple.invalid'])


class TestParcours(unittest.TestCase):
    def test_parcours_gmail_icloud_orange(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node absent : parcours NON contrôlé')
        from tests import session_http
        from tests.lanceur.test_serveur import demarrer
        from tests.interface.test_interface import WEB, arreter
        with tempfile.TemporaryDirectory() as d:
            proc, port = demarrer(d, demo=True)
            try:
                r = subprocess.run([node, str(RACINE / 'tests' / 'interface' / 'parcours.cjs'), str(port), str(WEB / 'app.js'),
                                    str(WEB / 'index.html'), session_http.entete_cookie(port), 'prereglages'],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
                sortie = r.stdout.decode(errors='replace') + r.stderr.decode(errors='replace')
                self.assertEqual(r.returncode, 0, sortie)
                self.assertIn('PARCOURS PREREGLAGES COMPLET', sortie)
                print('\n' + [l for l in sortie.splitlines() if 'PARCOURS PREREGLAGES COMPLET' in l][0])
            finally:
                arreter(proc)


if __name__ == '__main__':
    unittest.main()
