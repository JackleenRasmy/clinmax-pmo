from django.urls import path

from .views import admin, auth, documents, home, hours, project, reports

urlpatterns = [
    path('login/', auth.login_view, name='login'),
    path('logout/', auth.logout_view, name='logout'),
    path('password/', auth.password_view, name='password'),
    path('', home.home, name='home'),
    path('search/', home.search, name='search'),
    path('projects/new/', documents.new_project, name='new_project'),
    path('projects/<int:pk>/', project.project, name='project'),
    path('projects/<int:pk>/do/<slug:action>/', project.do, name='do'),
    path('projects/<int:pk>/milestones/<int:mid>/complete/', project.complete, name='complete'),
    path('projects/<int:pk>/upload/', documents.upload, name='upload'),
    path('projects/<int:pk>/files/<int:vid>/', documents.download, name='download'),
    path('hours/', hours.hours, name='hours'),
    path('dashboard/', reports.dashboard, name='dashboard'),
    path('reports/', reports.reports, name='reports'),
    path('notifications/', admin.notifications, name='notifications'),
    path('audit/', admin.audit, name='audit'),
    path('rates/', admin.rates, name='rates'),
    path('admin/users/', admin.users, name='admin_users'),
    path('admin/users/new/', admin.user_edit, name='admin_user_new'),
    path('admin/users/<int:pk>/', admin.user_edit, name='admin_user'),
    path('admin/users/<int:pk>/reset/', admin.user_reset, name='admin_user_reset'),
    path('admin/roles/', admin.roles_save, name='admin_roles'),
    path('admin/settings/', admin.settings_view, name='admin_settings'),
    path('admin/departments/', admin.department_add, name='admin_departments'),
]
handler403 = 'web.views.errors.denied'
handler404 = 'web.views.errors.missing'
handler500 = 'web.views.errors.failed'
