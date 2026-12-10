# SPDX-License-Identifier: MIT
"""Textes de la page en français et en anglais : `mail/web/textes.js` (clé = texte français).
Mêmes clés dans les deux langues, aucune clé manquante pour index.html, app.js et les textes du serveur affichés
tels quels, aucun mot français resté dans l'anglais, fichier servi. Le rendu dans un navigateur se regarde à part."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from tests.interface.test_interface import INTERDITS_JS, arreter, obtenir
from tests.lanceur.test_serveur import demarrer

RACINE = Path(__file__).resolve().parents[2]
WEB = RACINE / 'mail' / 'web'
RACINE_MAIL = RACINE / 'mail'

# Mots français courants, cherchés comme mots entiers dans chaque texte anglais.
MOTS_FRANCAIS = ('le', 'la', 'les', 'des', 'du', 'une', 'est', 'pas', 'vous', 'votre', 'vos', 'avec', 'dans',
                 'pour', 'sur', 'aucun', 'aucune', 'rien', 'ou', 'et', 'boîte', 'boîtes', 'règle', 'règles',
                 'message reçu', 'envoyé', 'réglages', 'étiquette', 'dossier', 'corbeille', 'mot de passe')
# Noms qui restent tels quels : nom du dossier créé sur le serveur, nom des langues, mot à taper, produit tiers.
NOMS_GARDES = ('Suggestions de suppression', 'Langue / Language', 'Français', 'EFFACER', 'Le Chat (Mistral)', 'La Poste')


def textes():
    node = shutil.which('node')
    if not node:
        raise unittest.SkipTest('node absent : textes.js NON lu')
    script = ("const vm = require('vm'), fs = require('fs'); const c = {}; vm.createContext(c);"
              "vm.runInContext(fs.readFileSync(process.argv[1], 'utf8') + '\\n;globalThis.T = TEXTES;', c);"
              "process.stdout.write(JSON.stringify(c.T));")
    r = subprocess.run([node, '-e', script, str(WEB / 'textes.js')], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=30)
    if r.returncode:
        raise AssertionError(r.stderr.decode(errors='replace'))
    return json.loads(r.stdout.decode('utf-8'))


class TextesPage(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.textes, self.pile = [], []

    def handle_starttag(self, tag, attrs):
        for k, v in attrs:
            if k in ('title', 'aria-label', 'placeholder', 'alt') and v and v.strip():
                self.textes.append(' '.join(v.split()))
        if tag not in ('br', 'input', 'img', 'meta', 'link', 'hr', 'path', 'circle', 'rect', 'line', 'polyline'):
            self.pile.append(tag)

    def handle_endtag(self, tag):
        while self.pile and self.pile.pop() != tag:
            pass

    def handle_data(self, data):
        if data.strip() and not (self.pile and self.pile[-1] in ('script', 'style')):
            self.textes.append(' '.join(data.split()))


def cles_de_app():
    js = (WEB / 'app.js').read_text(encoding='utf-8')
    return [json.loads('"' + m.replace("\\'", "'").replace('"', '\\"') + '"')
            for m in re.findall(r"\btx\('((?:[^'\\\n]|\\.)*)'\)", js)]


def assistant_api_coupe():
    from mail import assistant_api
    return assistant_api.MOTIFS['coupe']


class TestTraductions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = textes()

    def test_memes_cles_dans_les_deux_langues(self):
        self.assertEqual(sorted(self.t), ['en', 'fr'])
        self.assertEqual(set(self.t['fr']), set(self.t['en']))
        self.assertGreater(len(self.t['en']), 900)
        for cle, valeur in self.t['fr'].items():
            self.assertEqual(cle, valeur)
        for cle, valeur in self.t['en'].items():
            self.assertTrue(isinstance(valeur, str) and valeur.strip(), cle)

    def test_aucune_cle_manquante_pour_app_js(self):
        js = (WEB / 'app.js').read_text(encoding='utf-8')
        bloc = js[js.index('const ERREURS = {'):js.index('\n};', js.index('const ERREURS = {'))]
        erreurs = [json.loads('"' + m.replace("\\'", "'").replace('"', '\\"') + '"')
                   for m in re.findall(r"^\s+\w+: '((?:[^'\\\n]|\\.)*)'", bloc, re.M)]
        self.assertGreater(len(erreurs), 40)
        self.assertIn('tx(ERREURS[code]', js)
        cles = cles_de_app() + erreurs
        self.assertGreater(len(cles), 600)
        self.assertEqual([c for c in cles if c not in self.t['en']], [])

    def test_aucune_cle_manquante_pour_la_page(self):
        p = TextesPage()
        p.feed((WEB / 'index.html').read_text(encoding='utf-8'))
        self.assertGreater(len(p.textes), 300)
        a_traduire = [c for c in p.textes if re.search(r'[A-Za-zÀ-ÿ]', c)]
        self.assertEqual([c for c in a_traduire if c not in self.t['en']], [])

    def test_textes_du_serveur_affiches_tels_quels(self):
        from mail import gestion_boites
        from mail.connecteurs import imap_smtp
        serveur = list(gestion_boites.MOTIFS.values()) + [a['texte'] for a in gestion_boites.AIDES]
        for v in imap_smtp.PREREGLAGES.values():
            serveur += [v[k] for k in ('nom_affiche', 'note', 'consigne', 'prerequis') if v.get(k)]
        from mail import assistant_api
        for f in assistant_api.FOURNISSEURS.values():
            serveur += [f[k] for k in ('nom', 'destination', 'conditions') if f.get(k)]
        serveur += [assistant_api.COUT, assistant_api.CE_QUI_PART, assistant_api.EXPERIMENTAL]
        self.assertEqual([c for c in serveur if c not in self.t['en']], [])
        # textes avec des nombres : la page cherche la clé où chaque nombre devient %d
        avec_nombres = list(assistant_api.MOTIFS.values()) + [assistant_api.VIDE,
                                                               imap_smtp.SANS_AUTORITES % ('3.13.1', '3.13')]
        avec_nombres += [a % 7 for a in assistant_api.ARRETS.values()]
        avec_nombres += [assistant_api.AVERTISSEMENT_LOCAL % (assistant_api.LOCAL_AVERTIR, assistant_api.CONTEXTE_OLLAMA)]
        self.assertEqual(len(assistant_api.ARRETS), 6)
        self.assertEqual([c for c in avec_nombres if re.sub(r'\d+', '%d', c) not in self.t['en']], [])
        # ces textes viennent des constantes, jamais d'une phrase écrite sur place
        source = (RACINE_MAIL / 'assistant_api.py').read_text(encoding='utf-8')
        self.assertIsNone(re.search(r"arret = '", source))
        self.assertIn("rendu['avertissement'] = AVERTISSEMENT_LOCAL % (LOCAL_AVERTIR, CONTEXTE_OLLAMA)", source)
        self.assertEqual(len(re.findall(r"arret = ARRETS\['\w+'\] % ", source)), 6)
        js = (WEB / 'app.js').read_text(encoding='utf-8')
        self.assertIn("txNombres(String(a.avertissement))", js)
        self.assertNotIn("a.avertissement + ' '", js)

    def test_nombres_repris_dans_l_anglais(self):
        self.assertEqual([c for c, v in self.t['en'].items() if c.count('%d') != v.count('%d')], [])
        self.assertIn('max_tokens = %d', self.t['en'][assistant_api_coupe()])

    def test_aucun_mot_francais_dans_l_anglais(self):
        motif = re.compile(r'(?<![\w’\'-])(?:%s)(?![\w’\'-])' % '|'.join(re.escape(m) for m in MOTS_FRANCAIS), re.I)
        restes = []
        for cle, valeur in self.t['en'].items():
            texte = valeur
            for nom in NOMS_GARDES:
                texte = texte.replace(nom, '')
            if motif.search(texte) or re.search(r'[àâçéèêëîïôûùœ]', texte, re.I) or re.search(r'[a-z] [:;!?]', texte):
                restes.append(valeur)
        self.assertEqual(restes, [])

    def test_le_controle_du_francais_mord(self):
        motif = re.compile(r'(?<![\w’\'-])(?:%s)(?![\w’\'-])' % '|'.join(re.escape(m) for m in MOTS_FRANCAIS), re.I)
        self.assertTrue(motif.search('Relever les boîtes'))
        self.assertFalse(motif.search('Fetch all mailboxes'))

    def test_textes_js_sans_html_ni_ressource(self):
        js = (WEB / 'textes.js').read_text(encoding='utf-8')
        self.assertIn('SPDX-License-Identifier: MIT', js[:200])
        for motif in INTERDITS_JS + (r'\burl\s*\(', r'\bfetch\s*\(', r'\bimport\b', r'\brequire\s*\('):
            self.assertIsNone(re.search(motif, js, re.I), motif)
        # seules adresses écrites : celles des services d'IA, déjà montrées en français (texte, jamais chargées)
        self.assertEqual(set(re.findall(r'https?://[^\s"<)]+', js)),
                         {'https://api.anthropic.com/v1/messages', 'https://api.mistral.ai/v1/chat/completions',
                          'http://127.0.0.1:'})

    def test_page_sans_html_construit(self):
        js = (WEB / 'app.js').read_text(encoding='utf-8')
        for motif in (r'\binnerHTML\b', r'\bouterHTML\b', r'insertAdjacentHTML', r'document\.write'):
            self.assertIsNone(re.search(motif, js), motif)
        self.assertIn("choix = memoire('luz-mail-langue')", js)
        # la langue part au serveur par le seul appel `reglages` (nom du dossier des suggestions), jamais ailleurs
        self.assertEqual(re.findall(r"corps: \{[^}]*lang[^}]*\}", js), ['corps: {langue: LANGUE}'])
        self.assertEqual(js.count("api('reglages', {corps: {langue: LANGUE}})"), 1)
        self.assertEqual(re.findall(r'\b(?:langue|lang)\s*:', js), ['langue:'])     # aucune autre clé envoyée

    def test_langue_du_serveur_fr_ou_en_seulement(self):
        from mail import services
        from socle.http_local import ErreurHTTP
        self.assertEqual(services.REGLAGES['langue'], ('fr', 'en'))
        with tempfile.TemporaryDirectory() as d:
            from mail.lancer import assembler
            serveur, svc = assembler(Path(d), demo=True)
            try:
                for v in ('de', 'EN', 'Fr', ' en', '', '__proto__', 'constructor', None, 1, ['en']):
                    with self.subTest(v=v):
                        with self.assertRaises(ErreurHTTP) as e:
                            svc.reglages_modifier({'langue': v})
                        self.assertEqual((e.exception.statut, e.exception.code), (422, 'reglage_invalide'))
                        self.assertEqual(svc.reglages({})['reglages'].get('langue', 'fr'), 'fr')
                self.assertEqual(svc.reglages_modifier({'langue': 'en'})['reglages']['langue'], 'en')
            finally:
                serveur.server_close()
                svc.fermer()
        # reprise nulle part : ni route, ni en-tête, ni page servie
        for module in ('routes.py', 'assistant_api.py', 'brouillons.py', 'gestion_boites.py'):
            self.assertNotIn('langue', (RACINE_MAIL / module).read_text(encoding='utf-8'), module)
        self.assertNotIn('langue', (RACINE_MAIL.parent / 'socle' / 'http_local.py').read_text(encoding='utf-8'))


@unittest.skipIf(os.name == 'nt', 'POSIX seulement (SIGTERM, select)')
class TestTextesServis(unittest.TestCase):
    def test_textes_js_servi_et_page_en_anglais(self):
        with tempfile.TemporaryDirectory() as d:
            proc, port = demarrer(d, demo=True)
            try:
                statut, entetes, corps, _ = obtenir(port, '/textes.js')
                self.assertEqual(statut, 200)
                self.assertEqual(corps, (WEB / 'textes.js').read_bytes())
                self.assertTrue(entetes.get('content-type', '').startswith('text/javascript'))
                statut, _, _, _ = obtenir(port, '/textes.js', session=False)
                self.assertEqual(statut, 401)
                statut, _, page, _ = obtenir(port, '/?lang=en')
                self.assertEqual(statut, 200)
                self.assertEqual(page, (WEB / 'index.html').read_bytes())
            finally:
                arreter(proc)


if __name__ == '__main__':
    unittest.main()
