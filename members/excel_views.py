from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import render, redirect

from openpyxl import load_workbook, Workbook

from .models import Member, Zone, ShepherdingGroup
from .views import (
    get_user_profile,
    allocate_member_to_shepherding_group
)


REQUIRED_COLUMNS = [
    'Full Name',
    'Date of Birth',
    'Phone Number',
    'Course',
    'Level',
    'Residential Area',
    'Zone',
]


# ==========================================
# DOWNLOAD EXCEL TEMPLATE
# ==========================================

@login_required
def download_member_template(request):

    profile = get_user_profile(request.user)

    if profile.role != 'chief_shepherd':
        return HttpResponseForbidden('Access denied.')

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'Members'

    sheet.append(REQUIRED_COLUMNS)

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )

    response['Content-Disposition'] = (
        'attachment; filename="APOSA_Member_Template.xlsx"'
    )

    workbook.save(response)

    return response


# ==========================================
# EXCEL MEMBER IMPORT
# ==========================================

@login_required
def excel_member_import(request):

    profile = get_user_profile(request.user)

    if profile.role != 'chief_shepherd':
        return HttpResponseForbidden(
            'Only the Chief Shepherd can import members.'
        )

    # ======================================
    # PREVIEW EXCEL FILE
    # ======================================

    if request.method == 'POST':

        action = request.POST.get('action')

        if action == 'preview':

            excel_file = request.FILES.get('excel_file')

            if not excel_file:
                messages.error(
                    request,
                    'Please select an Excel file.'
                )
                return redirect('excel_member_import')

            if not excel_file.name.lower().endswith('.xlsx'):
                messages.error(
                    request,
                    'Please upload an .xlsx Excel file.'
                )
                return redirect('excel_member_import')

            try:

                workbook = load_workbook(
                    excel_file,
                    data_only=True
                )

                sheet = workbook.active

                headers = [
                    str(cell.value).strip()
                    if cell.value is not None else ''
                    for cell in sheet[1]
                ]

                missing_columns = [
                    column for column in REQUIRED_COLUMNS
                    if column not in headers
                ]

                if missing_columns:

                    messages.error(
                        request,
                        'Missing columns: ' + ', '.join(missing_columns)
                    )

                    return redirect('excel_member_import')

                rows = []
                seen_phones = set()

                for row_number, values in enumerate(
                    sheet.iter_rows(min_row=2, values_only=True),
                    start=2
                ):

                    if not any(value is not None for value in values):
                        continue

                    data = dict(zip(headers, values))

                    full_name = str(
                        data.get('Full Name') or ''
                    ).strip()

                    phone = str(
                        data.get('Phone Number') or ''
                    ).strip()

                    course = str(
                        data.get('Course') or ''
                    ).strip()

                    level = str(
                        data.get('Level') or ''
                    ).strip()

                    area = str(
                        data.get('Residential Area') or ''
                    ).strip()

                    zone_name = str(
                        data.get('Zone') or ''
                    ).strip()

                    dob = data.get('Date of Birth')

                    row_errors = []

                    if not full_name:
                        row_errors.append('Full name is required.')

                    if not phone:
                        row_errors.append('Phone number is required.')

                    if not course:
                        row_errors.append('Course is required.')

                    if level.endswith('.0'):
                        level = level[:-2]

                    if level not in [
                        '100', '200', '300',
                        '400', '500', '600'
                    ]:
                        row_errors.append('Invalid level.')

                    if not area:
                        row_errors.append(
                            'Residential area is required.'
                        )

                    if isinstance(dob, datetime):
                        dob = dob.date()

                    elif isinstance(dob, str):

                        try:
                            dob = datetime.strptime(
                                dob.strip(),
                                '%Y-%m-%d'
                            ).date()

                        except ValueError:
                            dob = None

                    else:
                        dob = None

                    if not dob:
                        row_errors.append(
                            'Invalid date of birth. Use YYYY-MM-DD.'
                        )

                    zone_id = None

                    if zone_name:

                        zone = Zone.objects.filter(
                            name__iexact=zone_name
                        ).first()

                        if not zone:

                            row_errors.append(
                                f'Zone "{zone_name}" does not exist.'
                            )

                        else:
                            zone_id = zone.id

                    normalized_phone = phone.replace(' ', '')

                    if normalized_phone in seen_phones:

                        row_errors.append(
                            'Duplicate phone number in this Excel file.'
                        )

                    seen_phones.add(normalized_phone)

                    if Member.objects.filter(
                        phone_number=phone
                    ).exists():

                        row_errors.append(
                            'A member with this phone number already exists.'
                        )

                    rows.append({

                        'full_name': full_name,
                        'date_of_birth': (
                            dob.isoformat() if dob else ''
                        ),
                        'phone_number': phone,
                        'course': course,
                        'level': level,
                        'residential_area': area,
                        'zone_id': zone_id,
                        'zone_name': zone_name,
                        'errors': row_errors,
                        'row_number': row_number,

                    })

                request.session['excel_import_rows'] = rows

                valid_count = sum(
                    1 for row in rows if not row['errors']
                )

                return render(
                    request,
                    'excel_import_preview.html',
                    {
                        'rows': rows,
                        'valid_count': valid_count,
                        'error_count': len(rows) - valid_count,
                    }
                )

            except Exception as error:

                messages.error(
                    request,
                    f'Could not read Excel file: {error}'
                )

                return redirect('excel_member_import')

        # ==================================
        # CONFIRM IMPORT
        # ==================================

        elif action == 'confirm':

            rows = request.session.get(
                'excel_import_rows',
                []
            )

            if not rows:

                messages.error(
                    request,
                    'No preview data found. Upload the file again.'
                )

                return redirect('excel_member_import')

            valid_rows = [
                row for row in rows
                if not row['errors']
            ]

            imported = 0
            allocated = 0
            unallocated = 0

            try:

                with transaction.atomic():

                    created_members = []

                    for row in valid_rows:

                        if Member.objects.filter(
                            phone_number=row['phone_number']
                        ).exists():
                            continue

                        member = Member.objects.create(

                            full_name=row['full_name'],

                            date_of_birth=datetime.strptime(
                                row['date_of_birth'],
                                '%Y-%m-%d'
                            ).date(),

                            phone_number=row['phone_number'],

                            course=row['course'],

                            level=row['level'],

                            residential_area=row['residential_area'],

                            zone_id=row['zone_id'],

                            registered_by=request.user,

                        )

                        created_members.append(member)
                        imported += 1

                    # AUTOMATIC SHEPHERDING ALLOCATION

                    for member in created_members:

                        if member.level in ['100', '200', '300']:

                            try:

                                allocate_member_to_shepherding_group(
                                    member
                                )

                            except ValidationError:
                                pass

                            if ShepherdingGroup.objects.filter(
                                members=member
                            ).exists():

                                allocated += 1

                            else:
                                unallocated += 1

                request.session.pop(
                    'excel_import_rows',
                    None
                )

                return render(
                    request,
                    'excel_import_result.html',
                    {
                        'imported': imported,
                        'allocated': allocated,
                        'unallocated': unallocated,
                    }
                )

            except Exception as error:

                messages.error(
                    request,
                    f'Import failed: {error}'
                )

                return redirect('excel_member_import')

    return render(
        request,
        'excel_member_import.html'
    )