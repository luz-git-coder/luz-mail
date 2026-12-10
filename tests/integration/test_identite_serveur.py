# SPDX-License-Identifier: MIT
"""Une modification IMAP ne part que si l'UIDVALIDITY du dossier est connue et inchangée ; deux messages distincts
restent deux lignes. Faux serveur de `tests/imap/` seulement."""
from __future__ import annotations

import base64
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

from mail import mime
from mail.connecteur import MessageBrut
from mail.connecteurs.factice import Factice
from mail.services import Services, empreinte_contenu
from tests.imap import faux_imap as fx
from tests.imap.test_imap import message
from tests.imap.test_releve_et_dossiers_existants import Banc, suppressions


def modifications(s, depuis=0):
    return [c for c in s.commandes[depuis:] if re.search(r'\bUID (MOVE|COPY|STORE)\b', c, re.I)]


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestUidvaliditeExigee(Banc):
    def preparer(self):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle)
        self.a_fermer.append(s.arreter)
        s.boites['INBOX'].ajouter(message(1))
        s.boites['Trash'] = fx.Boite(uidvalidity=9, attributs=('\\Trash',))
        svc = self.services(s, releve=True)
        mid = next(v['id'] for v in svc._vues() if v['dossier'] == 'INBOX')
        return s, svc, mid

    def corbeille(self, svc, mid):
        a = svc.corbeille_apercu({'messages': [mid]})
        return svc.corbeille_executer({'messages': [mid], 'jeton': a['jeton'], 'empreinte': a['empreinte']})

    def marquer_lu(self, svc, mid):
        g = svc.groupe_apercu({'messages': [mid], 'action': 'marquer_lu'})
        return svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])

    def oublier_uidvalidity(self, svc):
        svc.cx.execute("UPDATE dossier SET uidvalidity = NULL WHERE nom = 'INBOX'")

    def test_corbeille_possible_quand_tout_concorde(self):
        s, svc, mid = self.preparer()
        self.assertEqual(self.corbeille(svc, mid)['deplaces'], [mid])
        self.assertEqual(len(s.boites['Trash'].messages), 1)

    def test_corbeille_refusee_si_uidvalidity_changee(self):
        s, svc, mid = self.preparer()
        s.boites['INBOX'].uidvalidity = 99
        d = len(s.commandes)
        r = self.corbeille(svc, mid)
        self.assertEqual(r['deplaces'], [])
        self.assertEqual(modifications(s, d), [])
        self.assertEqual(len(s.boites['INBOX'].messages), 1)

    def test_corbeille_refusee_si_uidvalidity_inconnue(self):
        s, svc, mid = self.preparer()
        self.oublier_uidvalidity(svc)
        d = len(s.commandes)
        self.assertEqual(self.corbeille(svc, mid)['deplaces'], [])
        self.assertEqual(modifications(s, d), [])
    def test_refus_dit_de_relever_si_numerotation_changee(self):
        s, svc, mid = self.preparer()
        s.boites['INBOX'].uidvalidity = 99
        self.assertEqual([e['motif'] for e in self.corbeille(svc, mid)['echecs']], ['releve_attendue'])
        s, svc, mid = self.preparer()
        s.boites['INBOX'].uidvalidity = 99
        g = svc.groupe_apercu({'messages': [mid], 'action': 'marquer_lu'})
        b = svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])
        self.assertEqual(([e['motif'] for e in b['echecs']], b['conflits']), (['releve_attendue'], []))

    def test_refus_dit_de_relever(self):
        s, svc, mid = self.preparer()
        self.oublier_uidvalidity(svc)
        self.assertEqual([e['motif'] for e in self.corbeille(svc, mid)['echecs']], ['releve_attendue'])
        g = svc.groupe_apercu({'messages': [mid], 'action': 'marquer_lu'})
        b = svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])
        self.assertEqual([e['motif'] for e in b['echecs']], ['releve_attendue'])

    def test_marquage_refuse_si_uidvalidity_inconnue(self):
        s, svc, mid = self.preparer()
        self.oublier_uidvalidity(svc)
        d = len(s.commandes)
        self.assertEqual(self.marquer_lu(svc, mid)['appliquees'], 0)
        self.assertEqual(modifications(s, d), [])
        self.assertEqual(suppressions(s), [])

    def test_marquage_refuse_par_le_service_avant_le_connecteur(self):
        s, svc, mid = self.preparer()
        self.oublier_uidvalidity(svc)
        appels = []
        svc.connecteurs['essai'].appliquer = lambda *a, **k: appels.append(a) or {}
        self.assertEqual(self.marquer_lu(svc, mid)['appliquees'], 0)
        self.assertEqual(appels, [])

    def test_marquage_possible_quand_tout_concorde(self):
        s, svc, mid = self.preparer()
        self.assertEqual(self.marquer_lu(svc, mid)['appliquees'], 1)


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestMessagesConfondus(Banc):
    def serveur(self, *octets, **dossiers):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle)
        self.a_fermer.append(s.arreter)
        for o in octets:
            s.boites['INBOX'].ajouter(o)
        for i, (nom, liste) in enumerate(sorted(dossiers.items())):
            s.boites[nom] = fx.Boite(uidvalidity=20 + i)
            for o in liste:
                s.boites[nom].ajouter(o)
        return s

    def lignes(self, svc):
        return sorted(svc.cx.execute('SELECT dossier, uid, objet FROM message').fetchall())

    def test_meme_message_id_deux_messages(self):
        a = message(1)
        b = message(2).replace(b'<m2@', b'<m1@')
        svc = self.services(self.serveur(a, b), releve=True)
        self.assertEqual(self.lignes(svc), [('INBOX', 1, 'Fictif 1'), ('INBOX', 2, 'Fictif 2')])

    def test_meme_message_id_deux_messages_deux_dossiers(self):
        b = message(2).replace(b'<m2@', b'<m1@')
        svc = self.services(self.serveur(message(1), Archives=[b]), releve=True)
        self.assertEqual(self.lignes(svc), [('Archives', 1, 'Fictif 2'), ('INBOX', 1, 'Fictif 1')])

    def test_memes_entetes_corps_different_meme_dossier(self):
        a = message(1)
        b = a.replace(b'corps 1', b'autre corps')
        svc = self.services(self.serveur(a, b), releve=True)
        self.assertEqual([l[:2] for l in self.lignes(svc)], [('INBOX', 1), ('INBOX', 2)])

    def test_meme_message_deux_dossiers_une_ligne(self):
        svc = self.services(self.serveur(message(1), Archives=[message(1)]), releve=True)
        self.assertEqual(len(self.lignes(svc)), 1)
        svc.releve({})
        self.assertEqual(len(self.lignes(svc)), 1)

    def test_trois_copies_une_ligne(self):
        svc = self.services(self.serveur(message(1), Archives=[message(1)], Projets=[message(1)]), releve=True)
        self.assertEqual(len(self.lignes(svc)), 1)

    def test_sans_message_id_memes_entetes_deux_messages(self):
        a = re.sub(rb'Message-ID: [^\r]*\r\n', b'', message(1))
        b = a.replace(b'corps 1', b'autre corps')
        svc = self.services(self.serveur(a, b), releve=True)
        self.assertEqual(len(self.lignes(svc)), 2)

    def fusionner(self, svc):
        """Ce qu'une version précédente laissait : une ligne, objet du message 1, place du message 2."""
        cx = svc.cx
        ident = cx.execute("SELECT id FROM message WHERE uid = 1").fetchone()[0]
        cx.execute('DELETE FROM message WHERE uid = 2')
        cx.execute('UPDATE message SET uid = 2 WHERE uid = 1')
        cx.execute("UPDATE dossier SET dernier_uid = 2, identite_verifiee = 0 WHERE nom = 'INBOX'")
        cx.commit()
        return ident

    def test_base_d_avant_lignes_retablies(self):
        s = self.serveur(message(1), message(2).replace(b'<m2@', b'<m1@'))
        svc = self.services(s, releve=True)
        ident = self.fusionner(svc)
        self.assertEqual(self.lignes(svc), [('INBOX', 2, 'Fictif 1')])
        svc.releve({})
        self.assertEqual(self.lignes(svc), [('INBOX', 1, 'Fictif 1'), ('INBOX', 2, 'Fictif 2')])
        self.assertEqual(svc.cx.execute("SELECT objet FROM message WHERE id = ?", (ident,)).fetchone()[0], 'Fictif 1')

    @unittest.skipUnless(sqlite3.sqlite_version_info >= (3, 35), 'DROP COLUMN absent (⚪)')
    def test_base_d_avant_sans_colonne(self):
        s = self.serveur(message(1), message(2).replace(b'<m2@', b'<m1@'))
        svc = self.services(s, releve=True)
        self.fusionner(svc)
        svc.cx.execute('ALTER TABLE dossier DROP COLUMN identite_verifiee')
        svc.cx.commit()
        svc.fermer()
        svc = self.services(s, releve=True)
        self.assertEqual(self.lignes(svc), [('INBOX', 1, 'Fictif 1'), ('INBOX', 2, 'Fictif 2')])
        svc.releve({})
        self.assertEqual(len(self.lignes(svc)), 2)

    def marquer_lu(self, s, svc, mid):
        d = len(s.commandes)
        g = svc.groupe_apercu({'messages': [mid], 'action': 'marquer_lu'})
        self.assertEqual(svc.tri_appliquer({'jeton': g['jeton'], 'empreinte': g['empreinte']}, id=g['passe'])
                         ['appliquees'], 1)
        envoi = [c for c in s.commandes[d:] if re.search(r'\b(SELECT|UID STORE)\b', c)]
        return [re.sub(r'^\S+ ', '', c) for c in envoi]

    def verifier_original_vise(self, s, svc, dossier):
        orig, = svc.cx.execute("SELECT id FROM message WHERE texte LIKE '%corps 1%'").fetchone()
        forge, = svc.cx.execute("SELECT id FROM message WHERE texte LIKE '%autre corps%'").fetchone()
        self.assertEqual(svc.cx.execute('SELECT dossier, uid FROM message WHERE id = ?', (orig,)).fetchone(),
                         (dossier, 1))
        self.assertLessEqual({orig, forge}, {v['id'] for v in svc._vues()})
        self.assertEqual(self.marquer_lu(s, svc, orig)[-2:],
                         ['SELECT "%s"' % dossier, 'UID STORE 1 +FLAGS.SILENT (\\Seen)'])
        self.assertIn('\\Seen', s.boites[dossier].messages[1][0])
        self.assertNotIn('\\Seen', s.boites['INBOX'].messages[1][0])

    def test_copie_au_corps_different_ne_prend_pas_la_place(self):
        s = self.serveur(Factures=[message(1)])
        svc = self.services(s, releve=True)
        s.boites['INBOX'].ajouter(message(1).replace(b'corps 1', b'autre corps'))
        svc.releve({})
        svc.releve({})
        self.assertEqual([l[:2] for l in self.lignes(svc)], [('Factures', 1), ('INBOX', 1)])
        self.verifier_original_vise(s, svc, 'Factures')

    def test_copie_au_corps_different_boite_a_libelles(self):
        s = fx.FauxServeurImap(cert=self.cert, cle=self.cle, libelles=True)
        self.a_fermer.append(s.arreter)
        s.boites['Factures'] = fx.Boite(uidvalidity=20)
        s.boites['Tous'] = fx.Boite(uidvalidity=21, attributs=('\\All',))
        s.boites['Factures'].ajouter(message(1))
        s.boites['Tous'].ajouter(message(1))
        svc = self.services(s, releve=True)
        forge = message(1).replace(b'corps 1', b'autre corps')
        s.boites['INBOX'].ajouter(forge)
        s.boites['Tous'].ajouter(forge)
        for _ in range(3):
            svc.releve({})
        self.assertEqual(len(self.lignes(svc)), 2)
        self.verifier_original_vise(s, svc, 'Factures')

    def test_sans_message_id_copie_au_corps_different(self):
        a = re.sub(rb'Message-ID: [^\r]*\r\n', b'', message(1))
        s = self.serveur(Factures=[a])
        svc = self.services(s, releve=True)
        svc.cx.execute("UPDATE message SET uid = -rowid")     # place inconnue : déplacé sans UID rendu
        svc.cx.commit()
        s.boites['INBOX'].ajouter(a.replace(b'corps 1', b'autre corps'))
        svc.releve({})
        textes = sorted(l[0] for l in svc.cx.execute('SELECT texte FROM message').fetchall())
        self.assertEqual(len(textes), 2)
        self.assertIn('corps 1', textes[1])

    def copies_de_surete(self):
        return sorted(Path(self.tmp.name).rglob('*.avant-migration-*'))

    @unittest.skipUnless(sqlite3.sqlite_version_info >= (3, 35), 'DROP COLUMN absent (⚪)')
    def test_base_sans_colonne_de_contenu(self):
        s = self.serveur(Factures=[message(1)], Projets=[message(1)])
        svc = self.services(s, releve=True)
        self.assertEqual(len(self.lignes(svc)), 1)
        svc.cx.execute('ALTER TABLE message DROP COLUMN empreinte')
        svc.cx.commit()
        svc.fermer()
        avant = self.copies_de_surete()
        svc = self.services(s)
        self.assertEqual(len(self.copies_de_surete()), len(avant) + 1)
        self.assertEqual(svc.cx.execute('SELECT count(*) FROM message WHERE empreinte IS NULL').fetchone()[0], 0)
        s.boites['INBOX'].ajouter(message(1).replace(b'corps 1', b'autre corps'))
        svc.releve({})
        svc.releve({})
        self.assertEqual(len(self.lignes(svc)), 2)
        self.assertEqual(svc.cx.execute("SELECT dossier FROM message WHERE texte LIKE '%corps 1%'").fetchone()[0]
                         in ('Factures', 'Projets'), True)

    @unittest.skipUnless(sqlite3.sqlite_version_info >= (3, 35), 'DROP COLUMN absent (⚪)')
    def test_base_confondue_original_retrouve_sa_place(self):
        """Ce qu'une version précédente laissait : la fiche de l'original posée sur la copie au corps différent."""
        s = self.serveur(Factures=[message(1)])
        svc = self.services(s, releve=True)
        s.boites['INBOX'].ajouter(message(1).replace(b'corps 1', b'autre corps'))
        svc.cx.execute("UPDATE message SET dossier = 'INBOX'")
        svc.cx.execute("INSERT OR IGNORE INTO dossier (boite_id, nom, role, uidvalidity, nature, dernier_uid) "
                       "SELECT boite_id, 'INBOX', 'reception', 7, 'reel', 1 FROM dossier LIMIT 1")
        svc.cx.execute("UPDATE dossier SET dernier_uid = 1, identite_verifiee = 1")
        svc.cx.execute('ALTER TABLE message DROP COLUMN empreinte')
        svc.cx.commit()
        svc.fermer()
        svc = self.services(s, releve=True)
        self.assertEqual([l[:2] for l in self.lignes(svc)], [('Factures', 1), ('INBOX', 1)])
        self.verifier_original_vise(s, svc, 'Factures')


def composite(textes=(b'corps 1',), html=None, piece=None, entetes=b'', encodage=None):
    """Message multipart : parties texte, HTML à côté, pièce jointe (nom, type, contenu)."""
    parties = []
    for t in textes:
        if encodage == 'base64':
            parties.append(b'Content-Type: text/plain; charset=utf-8\r\nContent-Transfer-Encoding: base64\r\n\r\n'
                           + base64.b64encode(t) + b'\r\n')
        else:
            parties.append(b'Content-Type: text/plain; charset=utf-8\r\n\r\n' + t + b'\r\n')
    if html is not None:
        parties.append(b'Content-Type: text/html; charset=utf-8\r\n\r\n' + html + b'\r\n')
    if piece is not None:
        nom, ctype, contenu = piece
        parties.append(b'Content-Type: ' + ctype + b'\r\nContent-Disposition: attachment; filename="' + nom
                       + b'"\r\nContent-Transfer-Encoding: base64\r\n\r\n' + base64.b64encode(contenu) + b'\r\n')
    corps = b''.join(b'--frontiere\r\n' + p for p in parties) + b'--frontiere--\r\n'
    return (b'From: expediteur1@exemple.invalid\r\nTo: moi@exemple.invalid\r\nSubject: Facture 12\r\n'
            b'Date: Mon, 07 Dec 2026 10:01:00 +0100\r\nMessage-ID: <f12@exemple.invalid>\r\n' + entetes +
            b'MIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary="frontiere"\r\n\r\n' + corps)


@unittest.skipUnless(fx.openssl_disponible(), 'openssl absent : tests TLS non joués (⚪)')
class TestCopieInvisibleALaPage(Banc):
    """Une copie qui ne diffère que par ce que la page ne montre pas reste une autre fiche."""
    serveur = TestMessagesConfondus.serveur
    lignes = TestMessagesConfondus.lignes
    marquer_lu = TestMessagesConfondus.marquer_lu

    def deux_fiches_original_vise(self, original, copie):
        s = self.serveur(Factures=[original])
        svc = self.services(s, releve=True)
        s.boites['INBOX'].ajouter(copie)
        svc.releve({})
        svc.releve({})
        self.assertEqual([l[:2] for l in self.lignes(svc)], [('Factures', 1), ('INBOX', 1)])
        orig, = svc.cx.execute("SELECT id FROM message WHERE dossier = 'Factures' AND uid = 1").fetchone()
        self.assertEqual(self.marquer_lu(s, svc, orig)[-2:], ['SELECT "Factures"', 'UID STORE 1 +FLAGS.SILENT (\\Seen)'])
        self.assertNotIn('\\Seen', s.boites['INBOX'].messages[1][0])

    def test_html_different_a_cote_du_texte(self):
        self.deux_fiches_original_vise(composite(html=b'<p>corps 1</p>'),
                                       composite(html=b'<p><a href="https://piege.invalid">corps 1</a></p>'))

    def test_piece_jointe_meme_nom_type_taille_autre_contenu(self):
        self.deux_fiches_original_vise(composite(piece=(b'f12.pdf', b'application/pdf', b'%PDF-AAAA')),
                                       composite(piece=(b'f12.pdf', b'application/pdf', b'%PDF-BBBB')))

    def test_reponse_a_ajoute(self):
        self.deux_fiches_original_vise(composite(), composite(entetes=b'Reply-To: autre@piege.invalid\r\n'))

    def test_sixieme_partie_texte_differente(self):
        textes = [b'partie %d' % i for i in range(1, 7)]
        self.deux_fiches_original_vise(composite(textes=textes), composite(textes=textes[:5] + [b'piege']))

    def test_meme_message_autre_encodage_une_fiche(self):
        s = self.serveur(Factures=[composite()])
        svc = self.services(s, releve=True)
        s.boites['INBOX'].ajouter(composite(encodage='base64'))
        svc.releve({})
        svc.releve({})
        self.assertEqual(len(self.lignes(svc)), 1)

    def test_meme_message_composite_trois_dossiers_une_fiche(self):
        m = composite(html=b'<p>corps 1</p>', piece=(b'f12.pdf', b'application/pdf', b'%PDF-AAAA'))
        svc = self.services(self.serveur(m, Archives=[m], Projets=[m]), releve=True)
        svc.releve({})
        self.assertEqual(len(self.lignes(svc)), 1)

    @unittest.skipUnless(sqlite3.sqlite_version_info >= (3, 35), 'DROP COLUMN absent (⚪)')
    def test_base_d_avant_sans_empreinte_complete(self):
        m = composite(html=b'<p>corps 1</p>', piece=(b'f12.pdf', b'application/pdf', b'%PDF-AAAA'))
        s = self.serveur(message(1), Archives=[m], Projets=[m], Factures=[message(2)])
        svc = self.services(s, releve=True)
        avant = self.lignes(svc)
        self.assertEqual(len(avant), 3)
        for (mid,) in svc.cx.execute('SELECT id FROM message').fetchall():
            svc._poser_etiquette(mid, 'Suivi', 'utilisateur')
        svc.cx.execute('ALTER TABLE message DROP COLUMN empreinte_complete')
        svc.cx.commit()
        svc.fermer()
        copies = len(sorted(Path(self.tmp.name).rglob('*.avant-migration-*')))
        svc = self.services(s)
        self.assertEqual(len(sorted(Path(self.tmp.name).rglob('*.avant-migration-*'))), copies + 1)
        self.assertEqual(svc.cx.execute('SELECT max(identite_verifiee) FROM dossier').fetchone()[0], 0)
        for _ in range(2):
            svc.releve({})
            self.assertEqual(self.lignes(svc), avant)
        self.assertEqual(svc.cx.execute('SELECT count(*) FROM message WHERE empreinte_complete IS NULL').fetchone()[0], 0)
        self.assertEqual(svc.cx.execute('SELECT count(*) FROM message_etiquette').fetchone()[0], 3)


class TestChampsVisiblesCompares(unittest.TestCase):
    """Sans empreinte complète (connecteur qui ne la calcule pas, ligne d'avant), même Message-ID et même corps
    ne suffisent pas : un autre expéditeur, objet ou date fait une autre fiche."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def fiches(self, **autre):
        champs = dict(dossier='Factures', expediteur='a@exemple.invalid', message_id='<f12@exemple.invalid>',
                      objet='Facture 12', date_envoi='2026-12-07T10:01:00+01:00', texte='corps 1')
        conn = Factice([MessageBrut(uid=1, **champs)])
        svc = Services(str(Path(self.tmp.name, 'base.sqlite')), str(Path(self.tmp.name, 'journal')),
                       boites=[('essai', 'Essai', 'moi@exemple.invalid', conn)])
        self.addCleanup(svc.fermer)
        svc.releve({})
        conn.ajouter(MessageBrut(uid=1, **dict(champs, dossier='INBOX', **autre)))
        svc.releve({})
        return sorted(svc.cx.execute('SELECT dossier, uid FROM message').fetchall())

    def test_meme_message_une_fiche(self):
        self.assertEqual(len(self.fiches()), 1)

    def test_autre_expediteur(self):
        self.assertEqual(self.fiches(expediteur='piege@exemple.invalid'), [('Factures', 1), ('INBOX', 1)])

    def test_autre_objet(self):
        self.assertEqual(self.fiches(objet='Facture 12 bis'), [('Factures', 1), ('INBOX', 1)])

    def test_autre_date(self):
        self.assertEqual(self.fiches(date_envoi='2026-12-08T10:01:00+01:00'), [('Factures', 1), ('INBOX', 1)])


REFERENCE = (b'From: expediteur1@exemple.invalid\r\nTo: moi@exemple.invalid\r\nSubject: Facture 12\r\n'
             b'Date: Mon, 07 Dec 2026 10:01:00 +0100\r\nMessage-ID: <f12@exemple.invalid>\r\n'
             b'Cc: =?utf-8?q?Fr=C3=A9d?= <c@exemple.invalid>\r\nReply-To: r@exemple.invalid\r\nMIME-Version: 1.0\r\n'
             b'Content-Type: multipart/mixed; boundary="frontiere"\r\n\r\n'
             b'--frontiere\r\nContent-Type: text/plain; charset=utf-8\r\n\r\ncorps 1\r\n'
             b'--frontiere\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<p>caf\xc3\xa9</p>\r\n'
             b'--frontiere\r\nContent-Type: application/pdf\r\nContent-Disposition: attachment; filename="f12.pdf"\r\n'
             b'Content-Transfer-Encoding: base64\r\n\r\nJVBERi1BQUFB\r\n--frontiere--\r\n')


class TestEmpreinteDeReference(unittest.TestCase):
    """Ces valeurs reconnaissent un message déjà en base. Si elles changent, chaque fiche existante sera recréée à
    la prochaine relecture depuis 0 : ce changement demande une migration et une relecture."""

    def test_empreintes_figees(self):
        c = mime.analyser(REFERENCE)
        self.assertEqual(c['empreinte_complete'], 'aaed22573ae72919d36b01badd3f0815037df7fc3761d92a5820c0367d3eb91c')
        self.assertEqual(empreinte_contenu(c['texte'], json.dumps(list(c['destinataires'])), c['liste_id'],
                                           c['list_unsubscribe']),
                         '75:b06998785e8b6045b61f6602dcd7440318162baeee7550a99d912337fd3a67b5')


if __name__ == '__main__':
    unittest.main()
