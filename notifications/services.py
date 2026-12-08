from .models import Notification


def notify(user, kind, title, message, link="", email=False):
    """Create an in-app notification; optionally email it if the user allows email notifications."""
    note = Notification.objects.create(user=user, kind=kind, title=title, message=message, link=link)
    if email:
        from accounts.services import send_plain_email
        from profiles.models import Profile

        profile = Profile.objects.filter(user=user).first()
        if profile is None or profile.notify_email:
            send_plain_email(f"Patient Portal: {title}", f"{message}\n\nSign in to the portal for details.", user.email)
    return note
