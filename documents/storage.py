"""Uploaded originals: checked by content, stored privately under a random name, never changed or removed."""
import hashlib
import secrets
import zipfile

from django.conf import settings
from django.db import transaction

from core.audit import record
from core.errors import RuleError

from .models import Document, DocumentVersion

ALLOWED = {'docx', 'xlsx', 'xls', 'pdf'}
MONEY_KINDS = {'PROPOSAL', 'AWARD', 'CLOSEFIN'}


def sniff(head, ext):
    """True when the first bytes match the extension, so a renamed program is refused."""
    if ext == 'pdf':
        return head.startswith(b'%PDF-')
    if ext in ('docx', 'xlsx'):
        return head.startswith(b'PK\x03\x04')
    if ext == 'xls':
        return head.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1')
    return False


def check_zip(path, ext):
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if sum(i.file_size for i in z.infolist()) > 300 * 1024 * 1024:
                raise RuleError('The file is too large once unpacked.')
            if any(n.startswith('/') or '..' in n for n in names):
                raise RuleError('The file is damaged.')
            if any(n.lower().endswith('vbaproject.bin') for n in names):
                raise RuleError('Files with macros are not accepted. Save it without macros and upload again.')
            need = 'word/document.xml' if ext == 'docx' else 'xl/workbook.xml'
            if need not in names:
                raise RuleError(f'This is not a valid .{ext} file.')
    except zipfile.BadZipFile:
        raise RuleError(f'This is not a valid .{ext} file.')


def path_of(version):
    return settings.UPLOAD_DIR / version.stored_name


@transaction.atomic
def store(user, project, kind, upload):
    from projects.access import require
    perm = {'INTAKE': 'intake.edit', 'PLAN': 'plan.edit', 'PROPOSAL': 'proposal.edit', 'AWARD': 'proposal.decide', 'BASELINE': 'baseline.edit',
            'CLOSEOUT': 'closeout.technical', 'CLOSEFIN': 'closeout.financial'}.get(kind, 'intake.edit')
    require(user, project, perm)
    name = (upload.name or 'file').replace('\\', '/').split('/')[-1][:200]
    ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    if ext not in ALLOWED:
        raise RuleError('Upload a Word (.docx), Excel (.xlsx or .xls) or PDF file. Old .doc files must be saved as .docx first.')
    if upload.size > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise RuleError(f'The file is larger than {settings.MAX_UPLOAD_MB} MB.')
    if not upload.size:
        raise RuleError('The file is empty.')
    settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    stored = f'{secrets.token_hex(16)}.{ext}'
    target, digest, head = settings.UPLOAD_DIR / stored, hashlib.sha256(), b''
    with open(target, 'xb') as out:
        for chunk in upload.chunks():
            head = head or chunk[:16]
            digest.update(chunk)
            out.write(chunk)
    try:
        if not sniff(head, ext):
            raise RuleError(f'The file content is not a real .{ext} file.')
        if ext in ('docx', 'xlsx'):
            check_zip(target, ext)
        doc = Document.objects.filter(project=project, kind=kind).first() or Document.objects.create(
            project=project, kind=kind, stage=project.stage, has_money=kind in MONEY_KINDS)
        last = doc.versions.first()
        v = DocumentVersion.objects.create(document=doc, number=(last.number + 1) if last else 1, original_name=name,
                                           stored_name=stored, extension=ext, size=upload.size, sha256=digest.hexdigest(),
                                           uploaded_by=user)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    record(user, 'document_uploaded', f'Uploaded {doc.get_kind_display()}: {name}', new={'version': v.number, 'size': v.size},
           project=project, document=doc)
    if kind == 'PROPOSAL':
        from projects.workflow import proposal_replaced
        proposal_replaced(user, project)
    return v
