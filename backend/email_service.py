import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import logging
from typing import Optional
from .config import settings

logger = logging.getLogger(__name__)


def _send_via(host: str, port: int, login: str, password: str, msg: MIMEMultipart):
    """Single SMTP delivery attempt. Raises only if the message was NOT accepted.

    The connection is torn down in a finally so a failure on QUIT/close (which
    happens AFTER the server already accepted the message with 250 OK) does not
    propagate — otherwise the caller would treat an accepted send as a failure
    and re-send via the fallback, delivering the same email twice.
    """
    server = smtplib.SMTP(host, port)
    try:
        server.starttls()
        server.login(login, password)
        server.send_message(msg)
    finally:
        try:
            server.quit()
        except Exception:
            pass


def _primary_configured() -> bool:
    return bool(settings.SMTP_EMAIL and settings.SMTP_PASSWORD)


def _fallback_configured() -> bool:
    return bool(settings.SMTP_FALLBACK_HOST and settings.SMTP_FALLBACK_EMAIL
                and settings.SMTP_FALLBACK_PASSWORD)


def send_email(to_email: str, subject: str, html: str, reply_to: Optional[str] = None) -> bool:
    """Send one HTML email via the primary SMTP (Resend), falling back to the
    secondary SMTP (Gmail) if the primary fails or isn't configured. Returns True
    if either delivery succeeded. Never raises — failures are logged and swallowed.

    From is always SMTP_FROM (info@dnevnik.trade); the fallback login is just an
    auth credential, not the visible sender. Now that the domain SPF includes
    Google, Gmail-sent mail still passes SPF for dnevnik.trade.
    """
    if not _primary_configured() and not _fallback_configured():
        logger.warning("SMTP not configured, skipping email to %s", to_email)
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"DnevnikTrade <{settings.SMTP_FROM or settings.SMTP_EMAIL}>"
    msg["To"] = to_email
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.attach(MIMEText(html, "html"))

    if _primary_configured():
        try:
            _send_via(settings.SMTP_HOST, settings.SMTP_PORT,
                      settings.SMTP_EMAIL, settings.SMTP_PASSWORD, msg)
            return True
        except Exception as e:
            logger.warning("Primary SMTP (%s) failed for %s: %s",
                           settings.SMTP_HOST, to_email, e)

    if _fallback_configured():
        try:
            _send_via(settings.SMTP_FALLBACK_HOST, settings.SMTP_FALLBACK_PORT,
                      settings.SMTP_FALLBACK_EMAIL, settings.SMTP_FALLBACK_PASSWORD, msg)
            logger.info("Email to %s delivered via fallback SMTP (%s)",
                        to_email, settings.SMTP_FALLBACK_HOST)
            return True
        except Exception as e:
            logger.error("Both primary and fallback SMTP failed for %s: %s", to_email, e)
            return False

    logger.error("Email to %s failed and no fallback SMTP configured", to_email)
    return False


def send_verification_email(to_email: str, token: str):
    """Send verification email with link."""
    verify_url = f"{settings.APP_URL}/verify-email?token={token}"

    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 500px; margin: 0 auto; padding: 40px 20px;">
        <div style="text-align: center; margin-bottom: 30px;">
            <img src="https://dnevnik.trade/icon.svg" alt="DnevnikTrade" width="40" height="40" style="border-radius: 10px;" />
            <h1 style="margin: 10px 0 0; font-size: 24px; color: #111;">DnevnikTrade</h1>
        </div>
        <h2 style="color: #111; font-size: 20px; margin-bottom: 10px;">Verify your email</h2>
        <p style="color: #555; font-size: 15px; line-height: 1.6;">
            Click the button below to verify your email address and activate your account.
        </p>
        <div style="text-align: center; margin: 30px 0;">
            <a href="{verify_url}" style="display: inline-block; padding: 12px 32px; background: linear-gradient(135deg, #3b82f6, #7c3aed); color: white; text-decoration: none; border-radius: 8px; font-weight: 600; font-size: 15px;">
                Verify Email
            </a>
        </div>
        <p style="color: #999; font-size: 12px;">
            If the button doesn't work, copy this link:<br>
            <a href="{verify_url}" style="color: #3b82f6;">{verify_url}</a>
        </p>
        <hr style="border: none; border-top: 1px solid #eee; margin: 30px 0;">
        <p style="color: #999; font-size: 11px; text-align: center;">
            This link expires in 24 hours. If you didn't create an account, ignore this email.
        </p>
    </div>
    """

    return send_email(to_email, "Verify your DnevnikTrade account", html)


def send_reset_email(to_email: str, token: str):
    """Send password reset email with link."""
    reset_url = f"{settings.APP_URL}/reset-password?token={token}"

    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 500px; margin: 0 auto; padding: 40px 20px;">
        <div style="text-align: center; margin-bottom: 30px;">
            <img src="https://dnevnik.trade/icon.svg" alt="DnevnikTrade" width="40" height="40" style="border-radius: 10px;" />
            <h1 style="margin: 10px 0 0; font-size: 24px; color: #111;">DnevnikTrade</h1>
        </div>
        <h2 style="color: #111; font-size: 20px; margin-bottom: 10px;">Reset your password</h2>
        <p style="color: #555; font-size: 15px; line-height: 1.6;">
            Click the button below to set a new password for your account.
        </p>
        <div style="text-align: center; margin: 30px 0;">
            <a href="{reset_url}" style="display: inline-block; padding: 12px 32px; background: linear-gradient(135deg, #3b82f6, #7c3aed); color: white; text-decoration: none; border-radius: 8px; font-weight: 600; font-size: 15px;">
                Reset Password
            </a>
        </div>
        <p style="color: #999; font-size: 12px;">
            If the button doesn't work, copy this link:<br>
            <a href="{reset_url}" style="color: #3b82f6;">{reset_url}</a>
        </p>
        <hr style="border: none; border-top: 1px solid #eee; margin: 30px 0;">
        <p style="color: #999; font-size: 11px; text-align: center;">
            This link expires in 1 hour. If you didn't request a password reset, ignore this email.
        </p>
    </div>
    """

    return send_email(to_email, "Reset your DnevnikTrade password", html)


def send_feature_request(from_user: str, from_email: str, title: str, description: str):
    """Send feature request email to support."""
    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 40px 20px;">
        <div style="text-align: center; margin-bottom: 30px;">
            <div style="display: inline-block; width: 40px; height: 40px; border-radius: 10px; background: linear-gradient(135deg, #3b82f6, #7c3aed); color: white; font-weight: bold; font-size: 20px; line-height: 40px;">T</div>
            <h1 style="margin: 10px 0 0; font-size: 24px; color: #111;">Feature Request</h1>
        </div>
        <table style="width: 100%; border-collapse: collapse; margin-bottom: 20px;">
            <tr><td style="padding: 8px; color: #999; font-size: 13px; width: 80px;">From:</td><td style="padding: 8px; color: #333; font-size: 14px;"><strong>{from_user}</strong> ({from_email})</td></tr>
            <tr><td style="padding: 8px; color: #999; font-size: 13px;">Title:</td><td style="padding: 8px; color: #333; font-size: 14px; font-weight: 600;">{title}</td></tr>
        </table>
        <div style="background: #f7f7f7; border-radius: 8px; padding: 20px; color: #333; font-size: 14px; line-height: 1.6; white-space: pre-wrap;">{description}</div>
    </div>
    """

    # Goes to the support inbox. SMTP_EMAIL is no longer a real address (it's
    # the Resend login "resend"), so route to the configured notify address.
    to = settings.SUPPORT_NOTIFY_EMAIL or settings.CRYPTO_NOTIFY_EMAIL or settings.SMTP_FALLBACK_EMAIL
    if not to:
        logger.warning("Feature request not sent — no support/notify email configured")
        return False
    return send_email(to, f"[Feature Request] {title}", html, reply_to=from_email)
