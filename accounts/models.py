import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac


class OTPMixin(models.Model):
    """Hashed, expiring, attempt-limited one-time code. The plain code is never stored."""

    otp_salt = models.CharField(max_length=32, blank=True)
    otp_hash = models.CharField(max_length=64, blank=True)
    otp_expires_at = models.DateTimeField(null=True, blank=True)
    otp_attempts = models.PositiveSmallIntegerField(default=0)
    otp_sends = models.PositiveSmallIntegerField(default=0)
    otp_last_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True

    def _digest(self, code):
        return salted_hmac("labconnect.otp", f"{self.otp_salt}:{code}", algorithm="sha256").hexdigest()

    def _refresh_send_window(self):
        last = self.otp_last_sent_at
        if last and (timezone.now() - last).total_seconds() > settings.OTP_SEND_WINDOW:
            self.otp_sends = 0

    def can_resend(self):
        self._refresh_send_window()
        if self.otp_sends >= settings.OTP_MAX_SENDS:
            return False
        last = self.otp_last_sent_at
        return not (last and (timezone.now() - last).total_seconds() < settings.OTP_RESEND_COOLDOWN)

    def issue_otp(self):
        """Generate a new code, store only its hash and return the plain code for delivery."""
        self._refresh_send_window()
        code = f"{secrets.randbelow(10**6):06d}"
        self.otp_salt = secrets.token_hex(8)
        self.otp_hash = self._digest(code)
        self.otp_expires_at = timezone.now() + timedelta(seconds=settings.OTP_TTL_SECONDS)
        self.otp_attempts = 0
        self.otp_sends += 1
        self.otp_last_sent_at = timezone.now()
        return code

    def check_otp(self, code):
        """Return 'ok', 'invalid', 'expired', 'locked' or 'none'. Caller must save()."""
        if not self.otp_hash:
            return "none"
        if self.otp_attempts >= settings.OTP_MAX_ATTEMPTS:
            return "locked"
        if not self.otp_expires_at or timezone.now() > self.otp_expires_at:
            return "expired"
        self.otp_attempts += 1
        if constant_time_compare(self._digest(code), self.otp_hash):
            self.otp_hash = ""  # single use
            self.otp_expires_at = None
            return "ok"
        return "invalid"

    @property
    def otp_seconds_left(self):
        if not self.otp_expires_at:
            return 0
        return max(0, int((self.otp_expires_at - timezone.now()).total_seconds()))


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra):
        if not email:
            raise ValueError("Email is required")
        user = self.model(email=self.normalize_email(email).lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra):
        extra.update(is_staff=True, is_superuser=True, is_active=True, is_email_verified=True)
        return self.create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    """Portal account. This is not an LIS patient record."""

    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=150)
    is_active = models.BooleanField(default=False)  # becomes True after email verification
    is_email_verified = models.BooleanField(default=False)
    is_staff = models.BooleanField(default=False)
    mfa_enabled = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    def __str__(self):
        return self.email

    def get_short_name(self):
        return self.full_name.split()[0] if self.full_name.strip() else self.email

    @property
    def initials(self):
        parts = self.full_name.split()
        return "".join(p[0] for p in parts[:2]).upper() or self.email[:1].upper()


class OneTimeCode(OTPMixin):
    class Purpose(models.TextChoices):
        EMAIL_VERIFY = "EMAIL_VERIFY", "Email verification"
        MFA = "MFA", "Sign-in verification"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="one_time_codes")
    purpose = models.CharField(max_length=20, choices=Purpose.choices)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "purpose"], name="uniq_otp_user_purpose")]


class UserSession(models.Model):
    """Lightweight record of a signed-in browser session, shown on the Security page."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tracked_sessions")
    session_key = models.CharField(max_length=40, unique=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(default=timezone.now)
