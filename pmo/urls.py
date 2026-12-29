from django.urls import include, path

urlpatterns = [path('', include('web.urls'))]
handler403 = 'web.views.errors.denied'
handler404 = 'web.views.errors.missing'
handler500 = 'web.views.errors.failed'
