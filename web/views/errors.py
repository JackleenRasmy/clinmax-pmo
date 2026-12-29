from django.shortcuts import render


def denied(request, exception=None):
    return render(request, 'web/error.html', {'title': 'Not allowed', 'text': 'Your role does not give access to this page.'}, status=403)


def missing(request, exception=None):
    return render(request, 'web/error.html', {'title': 'Not found', 'text': 'This page does not exist, or you do not have access to it.'}, status=404)


def failed(request):
    return render(request, 'web/error.html', {'title': 'Something went wrong',
                                              'text': 'The action was not completed and nothing was changed. Try again, or tell your administrator.'}, status=500)
