# app/monitoring/email_alerts.py
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import json
from datetime import datetime
from .snmp_alerts import Alert
from ..settings_store import get_all as get_all_settings


def _parse_recipients(raw: str) -> list:
    """Split a comma-separated recipient string into cleaned addresses."""
    return [e.strip() for e in (raw or "").split(",") if e.strip()]


class EmailAlertManager:
    """Email alerting for PAS Engine.

    Configuration is read from the runtime settings store (DB), which falls back
    to environment variables when unset. A fresh EmailAlertManager() is created
    per alert (see health_alerts.py), so edits from the dashboard take effect on
    the next alert with no API restart.
    """

    def __init__(self, settings: dict | None = None):
        s = settings or get_all_settings()
        self.smtp_host = s.get("smtp_host", "smtp.gmail.com")
        self.smtp_port = int(s.get("smtp_port") or 587)
        self.smtp_user = s.get("smtp_user", "")
        self.smtp_password = s.get("smtp_password", "")
        self.from_email = s.get("alert_from_email") or self.smtp_user or "alerts@pas-engine.local"
        self.to_emails = _parse_recipients(s.get("alert_to_emails", ""))
        self.enabled = str(s.get("email_alerts_enabled", "false")).lower() == "true"

    def _send(self, subject: str, body: str) -> tuple[bool, str]:
        """Low-level send. Returns (ok, error_message)."""
        if not self.to_emails:
            return False, "No recipient email addresses configured"

        msg = MIMEMultipart()
        msg["From"] = self.from_email
        msg["To"] = ", ".join(self.to_emails)
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain"))

        try:
            with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=20) as server:
                server.starttls()
                if self.smtp_user and self.smtp_password:
                    server.login(self.smtp_user, self.smtp_password)
                server.send_message(msg)
            return True, ""
        except Exception as e:
            print(f"[EmailAlerts] SMTP Error: {e}")
            return False, str(e)

    async def send_alert(self, alert: Alert) -> bool:
        """Send an alert email if email alerting is enabled and configured."""
        if not self.enabled:
            return False

        subject = f"[{alert.severity.name}] PAS Engine Alert: {alert.name}"
        body = f"""
PAS Engine Alert Notification
=============================

Alert ID: {alert.alert_id}
Severity: {alert.severity.name}
Category: {alert.category.value}
Service: {alert.source}
Time: {datetime.fromtimestamp(alert.timestamp)}

Message:
{alert.message}

Details:
{json.dumps(alert.details, indent=2)}

---
This is an automated alert from PAS Engine.
        """
        ok, _ = self._send(subject, body)
        return ok

    def send_test(self) -> tuple[bool, str]:
        """Send a test email using the current config, ignoring the enabled flag.

        Returns (ok, message) so the dashboard can show a precise result.
        """
        if not self.to_emails:
            return False, "Add at least one recipient email before testing"
        subject = "PAS Engine — Test Alert Email"
        body = (
            "This is a test email from the PAS Engine alert system.\n\n"
            f"Sent at: {datetime.now()}\n"
            f"From: {self.from_email}\n"
            f"To: {', '.join(self.to_emails)}\n\n"
            "If you received this, email alerts are configured correctly."
        )
        ok, err = self._send(subject, body)
        if ok:
            return True, f"Test email sent to {', '.join(self.to_emails)}"
        return False, err or "Failed to send test email"
