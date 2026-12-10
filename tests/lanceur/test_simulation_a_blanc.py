# SPDX-License-Identifier: MIT
"""Simulation À BLANC : `tri_simuler` ne change rien dans la base (empreinte de toutes les tables
identique avant / après) ni dans le journal fichier. Contrôle positif : une écriture pendant la
simulation (mutant) est bien vue par la même sonde."""
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from mail.lancer import assembler

HORLOGE = lambda: datetime(2026, 12, 7, 18, 0, tzinfo=timezone.utc)  # noqa: E731


def empreinte_base(cx):
    h = hashlib.sha256()
    for (table,) in cx.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name").fetchall():
        for ligne in cx.execute('SELECT * FROM "%s" ORDER BY 1' % table).fetchall():
            h.update(json.dumps([table, list(ligne)], default=str).encode('utf-8'))
    return h.hexdigest()


def empreinte_journal(dossier):
    return sorted((p.name, p.read_bytes()) for p in Path(dossier, 'journal').glob('*'))


class TestSimulationABlanc(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.serveur, self.services = assembler(self.tmp.name, demo=True, horloge=HORLOGE)

    def tearDown(self):
        self.serveur.server_close()
        self.services.fermer()
        self.tmp.cleanup()

    def ids(self):
        return [r['id'] for r in self.services.regles({})['regles']]

    def test_demo_chargee(self):
        e = self.services.etat({})
        self.assertEqual((e['boites'], e['messages'], e['regles'], e['demo']), (2, 8, 7, True))   # 7 règles
        self.assertTrue(all(r['statut'] == 'inactive' for r in self.services.regles({})['regles']))

    def test_rien_ne_change(self):
        avant_base, avant_journal = empreinte_base(self.services.cx), empreinte_journal(self.tmp.name)
        plan = self.services.tri_simuler({'regles': self.ids()})
        self.assertGreater(len(plan['operations']), 0)
        self.assertEqual(empreinte_base(self.services.cx), avant_base)
        self.assertEqual(empreinte_journal(self.tmp.name), avant_journal)

    def test_plan_attendu_sur_la_demo(self):
        plan = self.services.tri_simuler({'regles': self.ids()})
        par_message = {}
        for o in plan['operations']:
            par_message.setdefault(o['message_id'], []).append(o['action'])
        self.assertEqual(par_message.get('pro:INBOX:1'), ['etiqueter', 'archiver'])
        self.assertEqual(par_message.get('pro:INBOX:4'), ['etiqueter', 'preparer_brouillon'])
        self.assertNotIn('pro:INBOX:5', par_message)  # mail piégé : aucune règle ne le vise
        self.assertEqual(plan['messages_touches'], len(par_message))

    def test_sonde_voit_une_ecriture(self):
        """Mutant : une simulation qui écrirait. La sonde DOIT voir la différence."""
        avant = empreinte_base(self.services.cx)
        vraie = self.services.tri_simuler

        def mutante(p):
            self.services.cx.execute("UPDATE message SET lu = 1 WHERE id = 'pro:INBOX:2'")
            return vraie(p)
        with mock.patch.object(self.services, 'tri_simuler', mutante):
            self.services.tri_simuler({'regles': self.ids()})
        self.assertNotEqual(empreinte_base(self.services.cx), avant)

    def test_regle_inline_invalide_refusee(self):
        from socle.http_local import ErreurHTTP
        with self.assertRaises(ErreurHTTP) as ctx:
            self.services.tri_simuler({'definitions': [{'format': 1, 'nom': 'x', 'si': {'champ': 'lu', 'op': 'vrai'},
                                                         'alors': [{'action': 'supprimer'}]}]})
        self.assertEqual(ctx.exception.statut, 422)


if __name__ == '__main__':
    unittest.main()
