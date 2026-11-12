from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Count
from django.db.models.deletion import ProtectedError
from django.http import HttpResponseForbidden
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.contrib import messages

from .models import (
    Member,
    Zone,
    UserProfile,
    TransferRequest,
    ShepherdingGroup
)

from .forms import MemberForm


# =====================================================
# USER PROFILE
# =====================================================

def get_user_profile(user):
    profile, created = UserProfile.objects.get_or_create(
        user=user,
        defaults={'role': 'scout'}
    )
    return profile


def chief_shepherd_required(request):
    profile = get_user_profile(request.user)
    return profile.role == 'chief_shepherd'


# =====================================================
# ZONE REPRESENTATIVE HELPERS
# =====================================================

def assign_zone_representative(zone, user):

    previous_rep = zone.representative

    if previous_rep and previous_rep != user:
        previous_profile = get_user_profile(previous_rep)

        if previous_profile.role == 'zone_rep':
            previous_profile.role = 'scout'
            previous_profile.zone = None
            previous_profile.save()

    Zone.objects.filter(
        representative=user
    ).exclude(
        id=zone.id
    ).update(
        representative=None
    )

    zone.representative = user
    zone.save()

    profile = get_user_profile(user)
    profile.role = 'zone_rep'
    profile.zone = zone
    profile.save()


def remove_zone_representative(zone):

    previous_rep = zone.representative

    if not previous_rep:
        return

    zone.representative = None
    zone.save()

    profile = get_user_profile(previous_rep)

    if profile.role == 'zone_rep':
        profile.role = 'scout'
        profile.zone = None
        profile.save()


# =====================================================
# MAIN DASHBOARD
# =====================================================

@login_required
def dashboard(request):

    profile = get_user_profile(request.user)

    if profile.role == 'chief_shepherd':

        members = Member.objects.all()
        zones = Zone.objects.all()

        zone_data = [
            {
                'zone': zone,
                'member_count': zone.members.count()
            }
            for zone in zones
        ]

        context = {
            'role': profile.role,
            'total_members': members.count(),
            'total_zones': zones.count(),

            'unassigned_members': members.filter(
                zone__isnull=True
            ).count(),

            'confirmed_members': members.filter(
                zone_confirmed=True
            ).count(),

            'unconfirmed_members': members.filter(
                zone_confirmed=False
            ).count(),

            'pending_transfers': TransferRequest.objects.filter(
                status='pending'
            ).count(),

            'zones': zones,
            'zone_data': zone_data,

            'zone_labels': [zone.name for zone in zones],

            'zone_member_counts': [
                item['member_count'] for item in zone_data
            ],
        }

    elif profile.role == 'zone_rep':

        if profile.zone:
            members = Member.objects.filter(zone=profile.zone)
            zones = [profile.zone]

            zone_data = [{
                'zone': profile.zone,
                'member_count': members.count()
            }]

        else:
            members = Member.objects.none()
            zones = []
            zone_data = []

        context = {
            'role': profile.role,
            'total_members': members.count(),
            'total_zones': len(zones),

            'unassigned_members': members.filter(
                zone__isnull=True
            ).count(),

            'confirmed_members': members.filter(
                zone_confirmed=True
            ).count(),

            'unconfirmed_members': members.filter(
                zone_confirmed=False
            ).count(),

            'zones': zones,
            'zone_data': zone_data,
        }

    else:

        members = Member.objects.filter(
            registered_by=request.user
        )

        context = {
            'role': profile.role,
            'total_members': members.count(),
            'total_zones': 0,

            'unassigned_members': members.filter(
                zone__isnull=True
            ).count(),

            'confirmed_members': members.filter(
                zone_confirmed=True
            ).count(),

            'unconfirmed_members': members.filter(
                zone_confirmed=False
            ).count(),

            'zones': [],
            'zone_data': [],
        }

    return render(request, 'dashboard.html', context)


# =====================================================
# AUTOMATIC SHEPHERDING ALLOCATION
# =====================================================

def allocate_member_to_shepherding_group(member):

    if member.level not in ['100', '200', '300']:
        return None

    course = (member.course or '').strip().casefold()

    if not course:
        return None

    if ShepherdingGroup.objects.filter(members=member).exists():
        return None

    existing_groups = ShepherdingGroup.objects.select_related(
        'shepherd'
    ).annotate(
        student_count=Count('members')
    ).filter(
        student_count__lt=4
    ).order_by(
        'student_count',
        'shepherd__full_name'
    )

    for group in existing_groups:

        shepherd_course = (
            group.shepherd.course or ''
        ).strip().casefold()

        if shepherd_course == course:
            try:
                group.add_member(member)
                return group
            except ValidationError:
                continue

    shepherds = Member.objects.filter(
        level__in=['400', '500', '600']
    ).exclude(
        course=''
    ).exclude(
        shepherding_groups__isnull=False
    ).order_by(
        'full_name'
    )

    for shepherd in shepherds:

        shepherd_course = (
            shepherd.course or ''
        ).strip().casefold()

        if shepherd_course != course:
            continue

        try:
            with transaction.atomic():
                group = ShepherdingGroup.objects.create(
                    shepherd=shepherd
                )
                group.add_member(member)
                return group

        except ValidationError:
            continue

    return None


# =====================================================
# REGISTER MEMBER
# =====================================================

@login_required
def register_member(request):

    profile = get_user_profile(request.user)

    form = MemberForm(
        request.POST if request.method == 'POST' else None
    )

    if profile.role == 'scout':
        form.fields.pop('zone', None)

    elif profile.role == 'zone_rep':

        if profile.zone:
            form.fields['zone'].queryset = Zone.objects.filter(
                id=profile.zone_id
            )
        else:
            form.fields['zone'].queryset = Zone.objects.none()

    if request.method == 'POST' and form.is_valid():

        member = form.save(commit=False)
        member.registered_by = request.user

        if profile.role == 'scout':
            member.zone = None
            member.zone_confirmed = False

        elif profile.role == 'zone_rep':

            if not profile.zone:
                return render(request, 'register_member.html', {
                    'form': form,
                    'error': 'Your account has no assigned zone.'
                })

            member.zone = profile.zone
            member.zone_confirmed = True

        elif profile.role == 'chief_shepherd':
            member.zone_confirmed = member.zone is not None

        member.save()

        group = allocate_member_to_shepherding_group(member)

        if group:
            messages.success(
                request,
                f'{member.full_name} was registered and assigned to '
                f'{group.shepherd.full_name}.'
            )
        else:
            messages.success(
                request,
                f'{member.full_name} was registered successfully. '
                f'No suitable shepherding group was available.'
            )

        return redirect('member_list')

    return render(request, 'register_member.html', {
        'form': form
    })


# =====================================================
# BULK AUTOMATIC ALLOCATION
# =====================================================

@login_required
@require_POST
def auto_allocate_students(request):

    profile = get_user_profile(request.user)

    if profile.role != 'chief_shepherd':
        return HttpResponseForbidden(
            'Only the Chief Shepherd can allocate students.'
        )

    students = Member.objects.filter(
        level__in=['100', '200', '300']
    ).exclude(
        course=''
    ).order_by(
        'course',
        'level',
        'full_name'
    )

    allocated_count = 0

    for student in students:
        try:
            group = allocate_member_to_shepherding_group(student)

            if group:
                allocated_count += 1

        except ValidationError:
            continue

    remaining = Member.objects.filter(
        level__in=['100', '200', '300']
    ).exclude(
        course=''
    ).exclude(
        shepherding_groups_as_member__isnull=False
    ).distinct().count()

    messages.success(
        request,
        f'Automatic allocation completed. {allocated_count} students '
        f'allocated. {remaining} students remain unassigned.'
    )

    return redirect('shepherding_management')


# =====================================================
# MEMBER LIST
# =====================================================

@login_required
def member_list(request):

    profile = get_user_profile(request.user)

    if profile.role == 'chief_shepherd':
        members = Member.objects.select_related('zone').all()

    elif profile.role == 'zone_rep':
        members = Member.objects.select_related('zone').filter(
            zone=profile.zone
        )

    else:
        members = Member.objects.select_related('zone').filter(
            registered_by=request.user
        )

    search = request.GET.get('search', '').strip()

    if search:
        members = members.filter(
            Q(full_name__icontains=search)
            | Q(phone_number__icontains=search)
            | Q(residential_area__icontains=search)
        )

    return render(request, 'member_list.html', {
        'members': members,
        'search': search,
        'role': profile.role,
    })


# =====================================================
# REQUEST MEMBER TRANSFER
# =====================================================

@login_required
def request_transfer(request, member_id):

    profile = get_user_profile(request.user)

    if profile.role not in ['chief_shepherd', 'zone_rep']:
        return HttpResponseForbidden(
            'You are not authorized to request transfers.'
        )

    member = get_object_or_404(Member, id=member_id)

    if profile.role == 'zone_rep':
        if not profile.zone or member.zone_id != profile.zone_id:
            return HttpResponseForbidden(
                'You can only request transfers for members in your zone.'
            )

    zones = Zone.objects.exclude(id=member.zone_id)

    if request.method == 'POST':

        to_zone_id = request.POST.get('to_zone')
        reason = request.POST.get('reason', '').strip()

        if not reason:
            return render(request, 'request_transfer.html', {
                'member': member,
                'zones': zones,
                'error': 'Please provide a reason for the transfer.'
            })

        to_zone = get_object_or_404(zones, id=to_zone_id)

        if TransferRequest.objects.filter(
            member=member,
            status='pending'
        ).exists():

            return render(request, 'request_transfer.html', {
                'member': member,
                'zones': zones,
                'error': 'This member already has a pending transfer request.'
            })

        TransferRequest.objects.create(
            member=member,
            from_zone=member.zone,
            to_zone=to_zone,
            requested_by=request.user,
            reason=reason
        )

        messages.success(
            request,
            'Transfer request submitted successfully.'
        )

        return redirect('transfer_requests')

    return render(request, 'request_transfer.html', {
        'member': member,
        'zones': zones
    })


# =====================================================
# VIEW TRANSFER REQUESTS
# =====================================================

@login_required
def transfer_requests(request):

    profile = get_user_profile(request.user)

    if profile.role == 'chief_shepherd':

        transfers = TransferRequest.objects.select_related(
            'member',
            'from_zone',
            'to_zone',
            'requested_by'
        ).order_by('-created_at')

    elif profile.role == 'zone_rep':

        transfers = TransferRequest.objects.filter(
            requested_by=request.user
        ).select_related(
            'member',
            'from_zone',
            'to_zone'
        ).order_by('-created_at')

    else:
        return HttpResponseForbidden(
            'You are not authorized to view transfer requests.'
        )

    return render(request, 'transfer_requests.html', {
        'transfers': transfers,
        'role': profile.role
    })


# =====================================================
# REVIEW TRANSFER REQUEST
# =====================================================

@login_required
@require_POST
def review_transfer(request, transfer_id):

    profile = get_user_profile(request.user)

    if profile.role != 'chief_shepherd':
        return HttpResponseForbidden(
            'Only the Chief Shepherd can review transfer requests.'
        )

    transfer = get_object_or_404(
        TransferRequest.objects.select_related('member'),
        id=transfer_id
    )

    if transfer.status != 'pending':
        messages.warning(
            request,
            'This transfer request has already been reviewed.'
        )
        return redirect('transfer_requests')

    action = request.POST.get('action')

    if action == 'approve':

        if transfer.member.zone_id != transfer.from_zone_id:

            transfer.status = 'rejected'
            transfer.reviewed_by = request.user
            transfer.reviewed_at = timezone.now()
            transfer.save()

            messages.warning(
                request,
                'The transfer was rejected because the member zone '
                'had already changed.'
            )

            return redirect('transfer_requests')

        transfer.member.zone = transfer.to_zone
        transfer.member.zone_confirmed = True
        transfer.member.save(
            update_fields=['zone', 'zone_confirmed']
        )

        transfer.status = 'approved'

        messages.success(
            request,
            'Transfer request approved successfully.'
        )

    elif action == 'reject':

        transfer.status = 'rejected'

        messages.success(
            request,
            'Transfer request rejected.'
        )

    else:
        return HttpResponseForbidden('Invalid action.')

    transfer.reviewed_by = request.user
    transfer.reviewed_at = timezone.now()
    transfer.save()

    return redirect('transfer_requests')


# =====================================================
# CONFIRM MEMBER
# =====================================================

@login_required
@require_POST
def confirm_member(request, member_id):

    profile = get_user_profile(request.user)

    if profile.role != 'chief_shepherd':
        return HttpResponseForbidden(
            'Only the Chief Shepherd can confirm members.'
        )

    member = get_object_or_404(Member, id=member_id)

    member.zone_confirmed = True
    member.save(update_fields=['zone_confirmed'])

    messages.success(
        request,
        f'{member.full_name} has been confirmed.'
    )

    return redirect('member_list')


# =====================================================
# APOSA ADMIN DASHBOARD
# =====================================================

@login_required
def aposa_admin_dashboard(request):

    profile = get_user_profile(request.user)

    if profile.role != 'chief_shepherd':
        return HttpResponseForbidden(
            'Only the Chief Shepherd can access this dashboard.'
        )

    context = {
        'role': profile.role,

        'total_members': Member.objects.count(),

        'total_zones': Zone.objects.count(),

        'confirmed_members': Member.objects.filter(
            zone_confirmed=True
        ).count(),

        'pending_transfers': TransferRequest.objects.filter(
            status='pending'
        ).count(),

        'recent_members': Member.objects.select_related(
            'zone'
        ).order_by('-created_at')[:5],

        'recent_transfers': TransferRequest.objects.select_related(
            'member',
            'from_zone',
            'to_zone',
            'requested_by'
        ).filter(
            status='pending'
        ).order_by('-created_at')[:5],
    }

    return render(
        request,
        'admin_dashboard.html',
        context
    )


# =====================================================
# SHEPHERDING MANAGEMENT
# =====================================================

@login_required
def shepherding_management(request):

    profile = get_user_profile(request.user)

    if profile.role != 'chief_shepherd':
        return HttpResponseForbidden(
            'Only the Chief Shepherd can manage shepherding groups.'
        )

    if request.method == 'POST':

        action = request.POST.get('action')

        if action == 'remove_student':

            group = get_object_or_404(
                ShepherdingGroup,
                id=request.POST.get('group')
            )

            student = get_object_or_404(
                group.members,
                id=request.POST.get('student')
            )

            group.members.remove(student)

            messages.success(
                request,
                f'{student.full_name} has been removed from '
                f'{group.shepherd.full_name}\'s group.'
            )

            return redirect('shepherding_management')

        return HttpResponseForbidden('Invalid action.')

    groups = ShepherdingGroup.objects.select_related(
        'shepherd'
    ).prefetch_related(
        'members'
    ).order_by(
        'shepherd__course',
        'shepherd__full_name'
    )

    unassigned_students = Member.objects.filter(
        level__in=['100', '200', '300']
    ).exclude(
        course=''
    ).exclude(
        shepherding_groups_as_member__isnull=False
    ).order_by(
        'course',
        'level',
        'full_name'
    ).distinct()

    total_shepherds = Member.objects.filter(
        level__in=['400', '500', '600']
    ).exclude(course='').count()

    total_groups = groups.count()

    total_assigned = Member.objects.filter(
        shepherding_groups_as_member__isnull=False
    ).distinct().count()

    total_unassigned = unassigned_students.count()

    full_groups = 0
    available_groups = 0

    for group in groups:
        if group.members.count() >= 4:
            full_groups += 1
        else:
            available_groups += 1

    context = {
        'role': profile.role,
        'page': 'shepherding',
        'groups': groups,
        'unassigned_students': unassigned_students,
        'total_shepherds': total_shepherds,
        'total_groups': total_groups,
        'total_assigned': total_assigned,
        'total_unassigned': total_unassigned,
        'full_groups': full_groups,
        'available_groups': available_groups,
    }

    return render(
        request,
        'shepherding_management.html',
        context
    )


# =====================================================
# SHEPHERDING REPORT
# =====================================================

@login_required
def shepherding_report(request):

    profile = get_user_profile(request.user)

    if profile.role != 'chief_shepherd':
        return HttpResponseForbidden(
            'Only the Chief Shepherd can view this report.'
        )

    groups = ShepherdingGroup.objects.select_related(
        'shepherd'
    ).prefetch_related(
        'members'
    ).order_by(
        'shepherd__course',
        'shepherd__full_name'
    )

    total_shepherds = Member.objects.filter(
        level__in=['400', '500', '600']
    ).exclude(course='').count()

    total_groups = groups.count()

    total_assigned = Member.objects.filter(
        shepherding_groups_as_member__isnull=False
    ).distinct().count()

    total_unassigned = Member.objects.filter(
        level__in=['100', '200', '300']
    ).exclude(
        course=''
    ).exclude(
        shepherding_groups_as_member__isnull=False
    ).distinct().count()

    full_groups = 0
    available_groups = 0
    group_reports = []

    for group in groups:

        students = list(group.members.all())
        student_count = len(students)
        is_full = student_count >= 4

        if is_full:
            full_groups += 1
        else:
            available_groups += 1

        group_reports.append({
            'group': group,
            'students': students,
            'student_count': student_count,
            'available_spaces': 4 - student_count,
            'is_full': is_full,
        })

    eligible_students = total_assigned + total_unassigned

    allocation_percentage = (
        round((total_assigned / eligible_students) * 100)
        if eligible_students else 0
    )

    context = {
        'total_shepherds': total_shepherds,
        'total_groups': total_groups,
        'total_assigned': total_assigned,
        'total_unassigned': total_unassigned,
        'full_groups': full_groups,
        'available_groups': available_groups,
        'allocation_percentage': allocation_percentage,
        'group_reports': group_reports,
    }

    return render(
        request,
        'shepherding_report.html',
        context
    )


# =====================================================
# MANAGE ZONES
# =====================================================

@login_required
def manage_zones(request):

    if not chief_shepherd_required(request):
        return HttpResponseForbidden(
            'Only the Chief Shepherd can manage zones.'
        )

    if request.method == 'POST':

        action = request.POST.get('action')

        if action == 'add':

            name = request.POST.get('name', '').strip()

            if not name:
                messages.error(request, 'Zone name is required.')

            elif Zone.objects.filter(name__iexact=name).exists():
                messages.error(request, 'This zone already exists.')

            else:
                Zone.objects.create(name=name)
                messages.success(
                    request,
                    f'{name} was created successfully.'
                )

        elif action == 'edit':

            zone = get_object_or_404(
                Zone,
                id=request.POST.get('zone_id')
            )

            name = request.POST.get('name', '').strip()

            if not name:
                messages.error(request, 'Zone name is required.')

            elif Zone.objects.filter(
                name__iexact=name
            ).exclude(id=zone.id).exists():

                messages.error(
                    request,
                    'That zone name already exists.'
                )

            else:
                zone.name = name
                zone.save()
                messages.success(
                    request,
                    'Zone updated successfully.'
                )

        elif action == 'assign_representative':

            zone = get_object_or_404(
                Zone,
                id=request.POST.get('zone_id')
            )

            representative_id = request.POST.get('representative')

            if representative_id:

                representative = get_object_or_404(
                    User,
                    id=representative_id,
                    is_active=True
                )

                profile = get_user_profile(representative)

                if profile.role == 'chief_shepherd':
                    messages.error(
                        request,
                        'A Chief Shepherd cannot be assigned as a Zone Representative.'
                    )
                else:
                    assign_zone_representative(zone, representative)

                    messages.success(
                        request,
                        f'{representative.username} is now the representative '
                        f'of {zone.name}.'
                    )

            else:
                remove_zone_representative(zone)

                messages.success(
                    request,
                    'Zone representative removed successfully.'
                )

        elif action == 'delete':

            zone = get_object_or_404(
                Zone,
                id=request.POST.get('zone_id')
            )

            has_transfers = TransferRequest.objects.filter(
                Q(from_zone=zone) | Q(to_zone=zone)
            ).exists()

            if has_transfers:
                messages.error(
                    request,
                    'This zone cannot be deleted because it has transfer records.'
                )
            else:
                zone.delete()
                messages.success(
                    request,
                    'Zone deleted successfully.'
                )

        else:
            return HttpResponseForbidden('Invalid action.')

        return redirect('manage_zones')

    active_users = User.objects.filter(
        is_active=True
    ).order_by('username')

    for account in active_users:
        get_user_profile(account)

    zones = Zone.objects.select_related(
        'representative'
    ).prefetch_related(
        'members'
    ).order_by('name')

    return render(request, 'manage_zones.html', {
        'zones': zones,
        'users': active_users,
    })


# =====================================================
# MANAGE USER ROLES
# =====================================================

@login_required
def manage_user_roles(request):

    if not chief_shepherd_required(request):
        return HttpResponseForbidden(
            'Only the Chief Shepherd can manage user roles.'
        )

    if request.method == 'POST':

        user = get_object_or_404(
            User,
            id=request.POST.get('user_id')
        )

        role = request.POST.get('role')
        zone_id = request.POST.get('zone')

        valid_roles = [
            choice[0]
            for choice in UserProfile.ROLE_CHOICES
        ]

        if role not in valid_roles:
            messages.error(request, 'Invalid user role.')
            return redirect('manage_user_roles')

        if user == request.user and role != 'chief_shepherd':
            messages.error(
                request,
                'You cannot remove your own Chief Shepherd role.'
            )
            return redirect('manage_user_roles')

        profile = get_user_profile(user)

        if role == 'zone_rep':

            if not zone_id:
                messages.error(
                    request,
                    'Please select a zone for this representative.'
                )
                return redirect('manage_user_roles')

            zone = get_object_or_404(Zone, id=zone_id)

            assign_zone_representative(zone, user)

        else:

            Zone.objects.filter(
                representative=user
            ).update(representative=None)

            profile.role = role
            profile.zone = None
            profile.save()

        messages.success(
            request,
            f'{user.username}\'s role was updated successfully.'
        )

        return redirect('manage_user_roles')

    users_without_profiles = User.objects.filter(
        profile__isnull=True
    )

    for account in users_without_profiles:
        get_user_profile(account)

    users = User.objects.select_related(
        'profile',
        'profile__zone'
    ).order_by('username')

    zones = Zone.objects.all().order_by('name')

    return render(request, 'manage_user_roles.html', {
        'users': users,
        'zones': zones,
        'role_choices': UserProfile.ROLE_CHOICES,
    })


# =====================================================
# MANAGE MEMBER RECORDS
# =====================================================

@login_required
def manage_member_records(request):

    if not chief_shepherd_required(request):
        return HttpResponseForbidden(
            'Only the Chief Shepherd can manage member records.'
        )

    editing_member = None
    form = MemberForm()

    if request.method == 'POST':

        action = request.POST.get('action')

        if action == 'delete':

            member = get_object_or_404(
                Member,
                id=request.POST.get('member_id')
            )

            name = member.full_name

            try:
                member.delete()

                messages.success(
                    request,
                    f'{name} was deleted successfully.'
                )

            except ProtectedError:
                messages.error(
                    request,
                    f'{name} cannot be deleted because they are currently '
                    f'registered as a shepherd with an existing group.'
                )

            return redirect('manage_member_records')

        elif action == 'update':

            member = get_object_or_404(
                Member,
                id=request.POST.get('member_id')
            )

            form = MemberForm(
                request.POST,
                instance=member
            )

            if form.is_valid():

                updated_member = form.save(commit=False)

                updated_member.zone_confirmed = (
                    updated_member.zone is not None
                )

                updated_member.save()

                messages.success(
                    request,
                    'Member record updated successfully.'
                )

                return redirect('manage_member_records')

            editing_member = member

        else:
            return HttpResponseForbidden('Invalid action.')

    else:

        edit_id = request.GET.get('edit')

        if edit_id:

            editing_member = get_object_or_404(
                Member,
                id=edit_id
            )

            form = MemberForm(instance=editing_member)

    search = request.GET.get('search', '').strip()

    members = Member.objects.select_related(
        'zone',
        'registered_by'
    ).order_by('full_name')

    if search:
        members = members.filter(
            Q(full_name__icontains=search)
            | Q(phone_number__icontains=search)
            | Q(residential_area__icontains=search)
        )

    return render(request, 'manage_member_records.html', {
        'members': members,
        'search': search,
        'form': form,
        'editing_member': editing_member,
    })