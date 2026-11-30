from django.shortcuts import render, redirect
from django.contrib.auth import authenticate, login, logout
from django.contrib import messages
from django.contrib.auth.models import User
from django.views.decorators.http import require_POST


def user_login(request):
    if request.method == 'POST':
        username_or_email = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')

        if not username_or_email or not password:
            messages.error(request, 'Enter your username/email and password.')
            return render(request, 'login.html')

        # Check whether the user entered an email or username
        if '@' in username_or_email:
            matching_users = User.objects.filter(
                email__iexact=username_or_email
            )

            if matching_users.count() == 1:
                username = matching_users.first().username
            else:
                username = None
        else:
            username = username_or_email

        user = None

        if username:
            user = authenticate(
                request,
                username=username,
                password=password
            )

        if user is not None and user.is_active:
            login(request, user)
            return redirect('dashboard')

        messages.error(
            request,
            'Invalid username/email or password.'
        )

    return render(request, 'login.html')


@require_POST
def user_logout(request):
    logout(request)
    return redirect('login')