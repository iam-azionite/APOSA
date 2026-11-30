from django.shortcuts import render, redirect
from django.db import transaction
from django.contrib import messages
from .forms import CustomUserCreationForm
from members.models import UserProfile


def signup(request):

    if request.method == 'POST':

        form = CustomUserCreationForm(request.POST)

        if form.is_valid():

            try:
                with transaction.atomic():

                    user = form.save()

                    UserProfile.objects.get_or_create(
                        user=user,
                        defaults={'role': 'scout'}
                    )

                messages.success(
                    request,
                    'Your account was created successfully. You can now log in.'
                )

                return redirect('login')

            except Exception:
                messages.error(
                    request,
                    'We could not create your account. Please try again.'
                )

    else:
        form = CustomUserCreationForm()

    return render(request, 'signup.html', {'form': form})