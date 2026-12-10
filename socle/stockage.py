# SPDX-License-Identifier: MIT
"""Stockage SQLite. Copie généralisée de `luz-emploi/socle/stockage.py` (voir PROVENANCE.md) :
le chemin du schéma et la version attendue sont passés en paramètre au lieu d'être fixés."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class ErreurVersion(Exception):
    pass


def ouvrir(chemin, schema, version='1', check_same_thread=True):
    """Ouvre (ou crée en 0600) la base `chemin` et y applique le script `schema`.
    `check_same_thread=False` : seulement pour un appelant qui sérialise lui-même l'accès."""
    chemin = os.fspath(chemin)
    if chemin != ':memory:' and not os.path.exists(chemin):
        os.close(os.open(chemin, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    cx = sqlite3.connect(chemin, isolation_level=None, check_same_thread=check_same_thread)
    try:
        cx.execute('PRAGMA foreign_keys = ON')
        cx.execute('PRAGMA journal_mode = WAL')
        existe = cx.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
        if existe:
            lue = cx.execute("SELECT valeur FROM meta WHERE cle = ?", ('version_contrat',)).fetchone()
            if lue is None or lue[0] != version:
                raise ErreurVersion('version_contrat incompatible')
        cx.executescript(Path(schema).read_text(encoding='utf-8'))
        lue = cx.execute("SELECT valeur FROM meta WHERE cle = ?", ('version_contrat',)).fetchone()
        if lue is None or lue[0] != version:
            raise ErreurVersion('version_contrat incompatible')
        return cx
    except BaseException:
        cx.close()
        raise


@contextmanager
def transaction(cx):
    # La plus externe prend le verrou d'écriture dès le début (BEGIN IMMEDIATE) : deux connexions qui écrivent
    # s'attendent (délai de la connexion) au lieu d'échouer en « database is locked » en passant de lecture à écriture.
    externe = not getattr(cx, 'in_transaction', True)
    if externe:
        cx.execute('BEGIN IMMEDIATE')
    cx.execute('SAVEPOINT luz_transaction')
    try:
        yield cx
    except BaseException:
        cx.execute('ROLLBACK TO SAVEPOINT luz_transaction')
        cx.execute('RELEASE SAVEPOINT luz_transaction')
        if externe:
            cx.execute('ROLLBACK')
        raise
    else:
        cx.execute('RELEASE SAVEPOINT luz_transaction')
        if externe:
            cx.execute('COMMIT')
