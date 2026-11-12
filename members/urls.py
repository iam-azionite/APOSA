from django.urls import path
from . import views
from . import excel_views

urlpatterns = [
    path('dashboard/', views.dashboard, name='dashboard'),

    path('members/', views.member_list, name='member_list'),

    path(
        'members/register/',
        views.register_member,
        name='register_member'
    ),

    path(
        'members/<int:member_id>/transfer/',
        views.request_transfer,
        name='request_transfer'
    ),

    path(
        'members/<int:member_id>/confirm/',
        views.confirm_member,
        name='confirm_member'
    ),

    path(
        'transfers/',
        views.transfer_requests,
        name='transfer_requests'
    ),

    path(
        'transfers/<int:transfer_id>/review/',
        views.review_transfer,
        name='review_transfer'
    ),
path(
    'shepherding/auto-allocate/',
    views.auto_allocate_students,
    name='auto_allocate_students'
),
    path(
        'aposa-dashboard/',
        views.aposa_admin_dashboard,
        name='aposa_admin_dashboard'
    ),

    path(
        'shepherding/',
        views.shepherding_management,
        name='shepherding_management'
    ),
path(
    'shepherding/report/',
    views.shepherding_report,
    name='shepherding_report'
),
path(
    'members/import/',
    excel_views.excel_member_import,
    name='excel_member_import'
),

path(
    'members/import/template/',
    excel_views.download_member_template,
    name='download_member_template'
),
path(
    'manage-zones/',
    views.manage_zones,
    name='manage_zones'
),

path(
    'manage-user-roles/',
    views.manage_user_roles,
    name='manage_user_roles'
),

path(
    'manage-member-records/',
    views.manage_member_records,
    name='manage_member_records'
),
path(
    'admin-dashboard/',
    views.aposa_admin_dashboard,
    name='aposa_admin_dashboard'
),

path(
    'import-excel/',
    excel_views.excel_member_import,
    name='excel_member_import'
),
]



