import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import logging
from .config import settings

logger = logging.getLogger(__name__)

def send_verification_email(to_email: str, token: str):
    """Send verification email with link."""
    if not settings.SMTP_EMAIL or not settings.SMTP_PASSWORD:
        logger.warning("SMTP not configured, skipping verification email")
        return False

    verify_url = f"{settings.APP_URL}/verify-email?token={token}"

    msg = MIMEMultipart("alternative")
    msg["Subject"] = "Verify your DnevnikTrade account"
    msg["From"] = f"DnevnikTrade <{settings.SMTP_EMAIL}>"
    msg["To"] = to_email

    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 500px; margin: 0 auto; padding: 40px 20px;">
        <div style="text-align: center; margin-bottom: 30px;">
            <div style="display: inline-block; width: 40px; height: 40px; border-radius: 10px; background: linear-gradient(135deg, #3b82f6, #7c3aed); color: white; font-weight: bold; font-size: 20px; line-height: 40px;">T</div>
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

    msg.attach(MIMEText(html, "html"))

    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT) as server:
            server.starttls()
            server.login(settings.SMTP_EMAIL, settings.SMTP_PASSWORD)
            server.send_message(msg)
        logger.info(f"Verification email sent to {to_email}")
        return True
    except Exception as e:
        logger.error(f"Failed to send email to {to_email}: {e}")
        return False


def send_reset_email(to_email: str, token: str):
    """Send password reset email with link."""
    if not settings.SMTP_EMAIL or not settings.SMTP_PASSWORD:
        logger.warning("SMTP not configured, skipping reset email")
        return False

    reset_url = f"{settings.APP_URL}/reset-password?token={token}"

    msg = MIMEMultipart("alternative")
    msg["Subject"] = "Reset your DnevnikTrade password"
    msg["From"] = f"DnevnikTrade <{settings.SMTP_EMAIL}>"
    msg["To"] = to_email

    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 500px; margin: 0 auto; padding: 40px 20px;">
        <div style="text-align: center; margin-bottom: 30px;">
            <div style="display: inline-block; width: 40px; height: 40px; border-radius: 10px; background: linear-gradient(135deg, #3b82f6, #7c3aed); color: white; font-weight: bold; font-size: 20px; line-height: 40px;">T</div>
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

    msg.attach(MIMEText(html, "html"))

    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT) as server:
            server.starttls()
            server.login(settings.SMTP_EMAIL, settings.SMTP_PASSWORD)
            server.send_message(msg)
        logger.info(f"Reset email sent to {to_email}")
        return True
    except Exception as e:
        logger.error(f"Failed to send reset email to {to_email}: {e}")
        return False


def send_feature_request(from_user: str, from_email: str, title: str, description: str):
    """Send feature request email to support."""
    if not settings.SMTP_EMAIL or not settings.SMTP_PASSWORD:
        logger.warning("SMTP not configured, skipping feature request email")
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"[Feature Request] {title}"
    msg["From"] = f"DnevnikTrade <{settings.SMTP_EMAIL}>"
    msg["To"] = settings.SMTP_EMAIL
    msg["Reply-To"] = from_email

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

    msg.attach(MIMEText(html, "html"))

    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT) as server:
            server.starttls()
            server.login(settings.SMTP_EMAIL, settings.SMTP_PASSWORD)
            server.send_message(msg)
        logger.info(f"Feature request from {from_user}: {title}")
        return True
    except Exception as e:
        logger.error(f"Failed to send feature request: {e}")
        return False
