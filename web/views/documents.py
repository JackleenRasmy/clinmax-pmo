"""Attachments. Every uploaded file is stored as it is, with its versions, and can be downloaded; nothing is read from it."""
from django.contrib import messages
from django.http import FileResponse, Http404
from django.shortcuts import redirect
from django.views.decorators.http import require_POST

from core.audit import record
from core.errors import RuleError
from documents import storage
from documents.models import DocumentVersion
from projects import workflow as W
from projects.models import Stage

from .base import project_for, report

KIND_TAB = {'INTAKE': 0, 'PLAN': 1, 'PROPOSAL': 3, 'AWARD': 4, 'BASELINE': 5, 'CLOSEOUT': 7, 'CLOSEFIN': 7}
NEXT = {'INTAKE': 'Type the intake details in the form.', 'PLAN': 'Type the milestones in the table.',
        'PROPOSAL': 'Type the proposal amount and lines in the form.', 'AWARD': 'Record the client decision in the form.',
        'BASELINE': 'Type the milestones, people and hours in the baseline table.',
        'CLOSEOUT': 'Confirm the technical closeout points in the form.', 'CLOSEFIN': 'Confirm the financial closeout points in the form.'}


@require_POST
def upload(request, pk):
    p = project_for(request, pk)
    kind = request.POST.get('kind', '')
    f = request.FILES.get('file')
    if kind not in KIND_TAB or not f:
        messages.error(request, 'Choose a file to attach.')
        return redirect(f'/projects/{p.pk}/')
    if kind in ('PROPOSAL', 'AWARD', 'CLOSEFIN') and not request.user.has('finance.view'):
        raise Http404
    if kind in ('CLOSEOUT', 'CLOSEFIN') and (p.stage != Stage.CLOSEOUT or not p.is_open):
        messages.error(request, 'Closeout documents can be attached only while the project is in Closeout.')
        return redirect(f'/projects/{p.pk}/?tab=7')
    try:
        v = storage.store(request.user, p, kind, f)
    except RuleError as exc:
        report(request, exc)
    else:
        after = '' if kind == 'PROPOSAL' and p.stage == Stage.PLAN_CHECK else ' ' + NEXT[kind]
        messages.success(request, f'{v.original_name} is attached as version {v.number}.{after}')
    tab = 2 if kind == 'PROPOSAL' and p.stage == Stage.PLAN_CHECK else KIND_TAB[kind]
    return redirect(f'/projects/{p.pk}/?tab={tab}')


@require_POST
def new_project(request):
    f = request.FILES.get('file')
    try:
        p = W.create_project(request.user, request.POST.get('name', ''), request.POST.get('client', ''))
    except RuleError as exc:
        report(request, exc)
        return redirect('/')
    if f:
        try:
            v = storage.store(request.user, p, 'INTAKE', f)
        except RuleError as exc:
            report(request, exc)
            messages.warning(request, 'The project was created, but the file was not attached. Attach it on the Intake tab.')
            return redirect(f'/projects/{p.pk}/?tab=0')
        messages.success(request, f'Project created and {v.original_name} attached. Type the intake details in the form.')
    else:
        messages.success(request, 'Project created. Type the intake details in the form.')
    return redirect(f'/projects/{p.pk}/?tab=0')


def version_for(request, p, vid):
    v = DocumentVersion.objects.select_related('document').filter(pk=vid, document__project=p).first()
    if not v or (v.document.has_money and not request.user.has('finance.view')):
        raise Http404
    return v


def download(request, pk, vid):
    p = project_for(request, pk)
    v = version_for(request, p, vid)
    path = storage.path_of(v)
    if not path.exists():
        raise Http404('The stored file is missing. Ask your administrator to restore it from the backup.')
    record(request.user, 'document_downloaded', f'Downloaded {v.original_name}', project=p, document=v.document)
    return FileResponse(open(path, 'rb'), as_attachment=True, filename=v.original_name)

