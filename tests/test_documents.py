"""Attachments: checked by content, stored under a random name, kept with every version, never read."""
from django.core.files.uploadedfile import SimpleUploadedFile

from core.errors import AccessDenied, RuleError
from documents import storage
from projects.models import Stage

from .files import docx_bytes, pdf_bytes, xlsx_bytes
from .helpers import Base


class Attachments(Base):
    def test_word_excel_pdf_accepted_and_not_read(self):
        p = self.to_stage(Stage.INTAKE)
        for name, data in (('brief.docx', docx_bytes()), ('plan.xlsx', xlsx_bytes()), ('offer.pdf', pdf_bytes())):
            v = storage.store(self.bd, p, 'INTAKE', SimpleUploadedFile(name, data))
            self.assertIsNone(v.extracted)
            self.assertTrue(storage.path_of(v).exists())
            self.assertNotIn(name, v.stored_name)  # stored under a random name

    def test_bad_files_refused(self):
        p = self.to_stage(Stage.INTAKE)
        for name, data, msg in [('a.exe', b'MZ', 'Upload a Word'), ('a.pdf', b'MZ\x90\x00 not a pdf', 'not a real'),
                                ('a.docx', b'PK\x03\x04garbage', 'not a valid'), ('a.doc', b'x', 'saved as .docx'), ('a.pdf', b'', 'empty')]:
            with self.assertRaisesRegex(RuleError, msg):
                storage.store(self.bd, p, 'INTAKE', SimpleUploadedFile(name, data))
        self.assertFalse(p.documents.exists())

    def test_versions_kept(self):
        p = self.to_stage(Stage.INTAKE)
        a = storage.store(self.bd, p, 'INTAKE', SimpleUploadedFile('brief.docx', docx_bytes()))
        b = storage.store(self.bd, p, 'INTAKE', SimpleUploadedFile('brief.docx', docx_bytes('second')))
        self.assertEqual((a.document_id, a.number, b.number), (b.document_id, 1, 2))
        self.assertTrue(storage.path_of(a).exists() and storage.path_of(b).exists())

    def test_role_needed_to_attach(self):
        p = self.to_stage(Stage.INTAKE)
        with self.assertRaises(AccessDenied):
            storage.store(self.mem, p, 'INTAKE', SimpleUploadedFile('brief.docx', docx_bytes()))
