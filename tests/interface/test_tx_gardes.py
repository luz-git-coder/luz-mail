# SPDX-License-Identifier: MIT
"""Gardes de la traduction, jouées par node sur le vrai code de app.js : `tx` et `txNombres` sur des clés héritées et
des nombres, `?lang` hors fr / en refusé, aucun `<` dans les textes, aucune donnée de mail ni de l'IA passée par `tx`,
page sans session sans lien ni script."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
WEB = RACINE / 'mail' / 'web'

# Seuls arguments non littéraux admis : des textes fixes du serveur (listes fermées vues par test_traductions).
ARGUMENTS_TX = {'a.ce_qui_part', 'a.conditions', 'a.cout', 'a.destination', 'a.mention', 'a.texte', "e.detail || ''",
                "ERREURS[code] || ''", 'f.conditions', 'f.destination', 'f.nom', 'g.consigne', 'p.consigne',
                "p.note || ''", 'p.prerequis', "String(r.detail || '')", 'String(x.detail)', 'texte', 'x.nom_affiche'}
ARGUMENTS_TX_NOMBRES = {'String(a.avertissement)', "String(certificats.texte || '')", 'String(r.motif)', 'texte'}

SONDE = r"""
const fs = require('fs'), vm = require('vm');
const [app, textes, cas] = process.argv.slice(1);
const js = fs.readFileSync(app, 'utf8');
const debut = js.indexOf('const LANGUE = (() => {'), fin = js.indexOf('// Les textes fixes de la page');
const mem = js.slice(js.indexOf('function memoire(cle, valeur) {'));
const memoire = mem.slice(0, mem.indexOf('\n}\n') + 3);
if (debut < 0 || fin < debut || !memoire.startsWith('function memoire')) { console.log('ANCRE'); process.exit(3); }
const sorties = [];
for (const c of JSON.parse(cas)) {
  const ctx = {location: {search: c.search}, navigator: {language: c.navigateur},
               localStorage: {getItem: () => c.memoire, setItem: () => {}}, URLSearchParams};
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(textes, 'utf8') + '\n' + memoire + '\n' + js.slice(debut, fin)
    + '\nthis.sortie = {langue: LANGUE, tx: (' + JSON.stringify(c.tx) + ').map(t => [typeof tx(t), tx(t)]),'
    + ' nombres: (' + JSON.stringify(c.nombres) + ').map(t => [typeof txNombres(t), txNombres(t)])};', ctx);
  sorties.push(ctx.sortie);
}
console.log(JSON.stringify(sorties));
"""

HERITEES = ['constructor', '__proto__', 'toString', 'hasOwnProperty', 'valueOf', '__defineGetter__']


def jouer(cas):
    node = shutil.which('node')
    if not node:
        raise unittest.SkipTest('node absent : gardes de tx NON contrôlées')
    r = subprocess.run([node, '-e', SONDE, str(WEB / 'app.js'), str(WEB / 'textes.js'), json.dumps(cas)],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    if r.returncode:
        raise AssertionError(r.stdout.decode(errors='replace') + r.stderr.decode(errors='replace'))
    return json.loads(r.stdout)


def cas(search='?lang=en', navigateur='fr-FR', memoire=None, tx=(), nombres=()):
    return {'search': search, 'navigateur': navigateur, 'memoire': memoire, 'tx': list(tx), 'nombres': list(nombres)}


class TestTxGardes(unittest.TestCase):
    def test_cles_heritees_rendues_telles_quelles(self):
        for s in jouer([cas(tx=HERITEES, nombres=HERITEES + ['toString 3', 'constructor 12 7'])]):
            self.assertEqual(s['langue'], 'en')
            self.assertEqual(s['tx'], [['string', t] for t in HERITEES])
            self.assertEqual(s['nombres'], [['string', t] for t in HERITEES + ['toString 3', 'constructor 12 7']])

    def test_nombres_repris_dans_l_ordre(self):
        s = jouer([cas(nombres=['Plafond de jetons du jour atteint (100000).',
                                'Plus de 4000 jetons estimés : un modèle local réglé au contexte par défaut d\'Ollama '
                                '(4096) coupe la fin. Réglez OLLAMA_CONTEXT_LENGTH ou num_ctx.',
                                'Plafond atteint : 8 tours par demande.', 'Texte inconnu 42'])])[0]
        self.assertEqual([t for _k, t in s['nombres']], [
            'Daily token limit reached (100000).',
            'More than 4000 estimated tokens: a local model left at Ollama’s default context (4096) cuts off the end. '
            'Set OLLAMA_CONTEXT_LENGTH or num_ctx.',
            'Limit reached: 8 turns per request.', 'Texte inconnu 42'])

    def test_lang_hors_fr_en_refuse(self):
        mauvais = ['de', 'EN', 'Fr', '__proto__', 'constructor', 'toString', 'hasOwnProperty', 'en ', '', 'en%00', 'e%6E%20']
        for nav, attendu in (('fr-FR', 'fr'), ('en-US', 'en')):
            sorties = jouer([cas(search='?lang=' + v, navigateur=nav, memoire=v) for v in mauvais])
            self.assertEqual([s['langue'] for s in sorties], [attendu] * len(mauvais), nav)
        self.assertEqual([s['langue'] for s in jouer([cas(search='?lang=en'), cas(search='?lang=fr', navigateur='en'),
                                                      cas(search='', memoire='en'), cas(search='?lang=xx', memoire='fr',
                                                                                         navigateur='en')])],
                         ['en', 'fr', 'en', 'fr'])

    def test_aucun_chevron_dans_les_textes(self):
        from tests.interface.test_traductions import textes
        t = textes()
        self.assertGreater(len(t['en']), 1000)
        self.assertEqual([c for c, v in t['en'].items() if '<' in c or '<' in v], [])

    def test_aucune_donnee_de_mail_ni_de_l_ia_dans_tx(self):
        js = (WEB / 'app.js').read_text(encoding='utf-8')

        def arguments(nom):
            vus = set()
            for m in re.finditer(r'\b%s\(' % nom, js):
                i, prof = m.end(), 1
                while prof:
                    if js[i] in '\'"`':                     # chaîne : ses parenthèses ne comptent pas
                        q, i = js[i], i + 1
                        while js[i] != q:
                            i += 2 if js[i] == '\\' else 1
                    prof += {'(': 1, ')': -1}.get(js[i], 0)
                    i += 1
                arg = js[m.end():i - 1]
                if not re.fullmatch(r"'[^'\\]*(?:\\.[^'\\]*)*'", arg):
                    vus.add(arg)
            return vus
        self.assertEqual(arguments('tx'), ARGUMENTS_TX)
        self.assertEqual(arguments('txNombres'), ARGUMENTS_TX_NOMBRES)


class TestPageSansSession(unittest.TestCase):
    def test_pages_du_socle_sans_lien_ni_script(self):
        from socle import http_local
        for nom in ('PAGE_SANS_SESSION', 'PAGE_OUVERTURE_REFUSEE'):
            page = getattr(http_local, nom).decode('utf-8')
            with self.subTest(page=nom):
                self.assertIn('Luz Mail', page)
                for motif in (r'<\s*a\b', r'\bhref\b', r'\bsrc\b', r'<\s*script', r'<\s*link', r'<\s*form', r'<\s*img',
                              r'<\s*iframe', r'<\s*meta\s+http-equiv', r'\bon\w+\s*=', r'https?:', r'//', r'url\s*\(',
                              r'<\s*style', r'\baction\s*='):
                    self.assertIsNone(re.search(motif, page, re.I), motif)
                balises = set(re.findall(r'<\s*(\w+)', page.lower()))
                self.assertIn('p', balises)
                self.assertLessEqual(balises, {'html', 'meta', 'title', 'p', 'h1', 'div', 'body', 'head'})


if __name__ == '__main__':
    unittest.main()
