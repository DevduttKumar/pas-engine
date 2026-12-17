# Email Alert Integration Guide

## Overview
Options for sending alerts via email alongside SNMP traps.

## Option 1: SMTP Email Alerts (Recommended)

### Implementation
Add an email alerting module similar to SNMP alerts:

```python
# app/monitoring/email_alerts.py
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication
import os

class EmailAlertManager:
    """Email alerting for PAS Engine"""
    
    def __init__(self):
        self.smtp_host = os.getenv('SMTP_HOST', 'smtp.gmail.com')
        self.smtp_port = int(os.getenv('SMTP_PORT', '587'))
        self.smtp_user = os.getenv('SMTP_USER', '')
        self.smtp_password = os.getenv('SMTP_PASSWORD', '')
        self.from_email = os.getenv('ALERT_FROM_EMAIL', 'alerts@pas-engine.local')
        self.to_emails = os.getenv('ALERT_TO_EMAILS', '').split(',')  # Comma-separated
        self.enabled = os.getenv('EMAIL_ALERTS_ENABLED', 'false').lower() == 'true'
    
    async def send_alert(self, alert: Alert):
        """Send alert via email"""
        if not self.enabled or not self.to_emails:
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
        
        msg = MIMEMultipart()
        msg['From'] = self.from_email
        msg['To'] = ', '.join(self.to_emails)
        msg['Subject'] = subject
        msg.attach(MIMEText(body, 'plain'))
        
        # Send email
        with smtplib.SMTP(self.smtp_host, self.smtp_port) as server:
            server.starttls()
            server.login(self.smtp_user, self.smtp_password)
            server.send_message(msg)
        
        return True
```

### Environment Variables
```bash
# Enable email alerts
export EMAIL_ALERTS_ENABLED=true

# SMTP Configuration (Gmail example)
export SMTP_HOST=smtp.gmail.com
export SMTP_PORT=587
export SMTP_USER=your-email@gmail.com
export SMTP_PASSWORD=your-app-password

# Alert recipients
export ALERT_FROM_EMAIL=pas-alerts@yourcompany.com
export ALERT_TO_EMAILS=admin@company.com,ops@company.com,manager@company.com
```

### Integration
Modify `health_alerts.py` to send both SNMP and email:

```python
async def _send_service_alert(self, service_name, severity, message, component):
    # Send SNMP trap
    await self._send_snmp_alert(service_name, severity, message, component)
    
    # Send email alert (new)
    try:
        from .email_alerts import EmailAlertManager
        email_manager = EmailAlertManager()
        await email_manager.send_alert(alert)
    except Exception as e:
        logger.error(f"Failed to send email alert: {e}")
```

---

## Option 2: AWS SES (Amazon Simple Email Service)

Best for production deployments on AWS.

```python
import boto3
from botocore.exceptions import ClientError

class AWSSESEmailManager:
    """AWS SES email alerting"""
    
    def __init__(self):
        self.client = boto3.client('ses', region_name=os.getenv('AWS_REGION', 'us-east-1'))
        self.from_email = os.getenv('SES_FROM_EMAIL')
        self.to_emails = os.getenv('SES_TO_EMAILS', '').split(',')
    
    async def send_alert(self, alert: Alert):
        try:
            response = self.client.send_email(
                Source=self.from_email,
                Destination={'ToAddresses': self.to_emails},
                Message={
                    'Subject': {'Data': f"[{alert.severity.name}] PAS Alert"},
                    'Body': {
                        'Text': {'Data': self._format_body(alert)}
                    }
                }
            )
            return True
        except ClientError as e:
            logger.error(f"SES error: {e}")
            return False
```

---

## Option 3: SendGrid (Third-party Service)

Best for reliability and analytics.

```python
from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import Mail

class SendGridAlertManager:
    """SendGrid email alerting"""
    
    def __init__(self):
        self.sg = SendGridAPIClient(api_key=os.getenv('SENDGRID_API_KEY'))
        self.from_email = os.getenv('SENDGRID_FROM_EMAIL')
        self.to_emails = os.getenv('SENDGRID_TO_EMAILS', '').split(',')
    
    async def send_alert(self, alert: Alert):
        message = Mail(
            from_email=self.from_email,
            to_emails=self.to_emails,
            subject=f"[{alert.severity.name}] PAS Engine Alert",
            plain_text_content=self._format_body(alert)
        )
        
        response = self.sg.send(message)
        return response.status_code == 202
```

---

## Option 4: Integration with Existing Alertmanager

Use Prometheus Alertmanager's email receiver (already configured).

### Current Alertmanager Config
Your `alertmanager.yml` already has SMTP settings:

```yaml
global:
  smtp_smarthost: 'localhost:587'
  smtp_from: 'alerts@pas-engine.local'

receivers:
  - name: 'email-alerts'
    email_configs:
      - to: 'admin@company.com'
        subject: 'PAS Engine Alert: {{ .GroupLabels.alertname }}'
        body: |
          {{ range .Alerts }}
          Alert: {{ .Annotations.summary }}
          Description: {{ .Annotations.description }}
          Severity: {{ .Labels.severity }}
          {{ end }}
```

### Enable Email in Alertmanager
Just update the alertmanager config and restart:

```bash
# Edit pas-backend/config/monitoring/alertmanager/alertmanager.yml
# Add email_configs to receivers

docker restart pas-alertmanager
```

---

## Option 5: Slack/Teams + Email (Hybrid)

Send critical alerts to Slack/Teams and all alerts via email.

```python
class MultiChannelAlertManager:
    """Send alerts to multiple channels"""
    
    async def send_alert(self, alert: Alert):
        tasks = []
        
        # Always send email
        tasks.append(self._send_email(alert))
        
        # Critical alerts also go to Slack
        if alert.severity in [AlertSeverity.CRITICAL, AlertSeverity.MAJOR]:
            tasks.append(self._send_slack(alert))
        
        # Telephony alerts go to specific channel
        if alert.category == AlertCategory.TELEPHONY:
            tasks.append(self._send_teams(alert))
        
        await asyncio.gather(*tasks, return_exceptions=True)
```

---

## Recommended Approach

### Phase 1: Basic SMTP (Quick Win)
1. Add `email_alerts.py` module
2. Configure SMTP settings via environment variables
3. Integrate with existing `health_alerts.py`
4. Test with Gmail/Office365

### Phase 2: Alertmanager Integration
1. Update `alertmanager.yml` with email receivers
2. Route critical alerts to email
3. Route warnings to dashboard only
4. Add PagerDuty/Opsgenie for critical

### Phase 3: Advanced Routing
1. Service-specific email lists
2. Time-based routing (business hours vs 24/7)
3. Escalation (email → Slack → SMS)
4. Alert grouping and throttling

---

## Email Template Examples

### Basic Text Email
```
Subject: [CRITICAL] PAS Engine Alert: SERVICE_DOWN_POSTGRESQL

Alert ID: PAS-1234567890
Severity: CRITICAL
Service: pas-database
Time: 2026-03-04 15:30:45 IST

PostgreSQL database is DOWN
Connection failed: Connection refused

Recommended Action:
1. Check if PostgreSQL container is running
2. Verify network connectivity
3. Check database logs: docker logs pas-postgres

---
PAS Engine Monitoring
```

### HTML Email (Rich formatting)
```html
<!DOCTYPE html>
<html>
<head>
    <style>
        .critical { color: #dc2626; background: #fee2e2; }
        .major { color: #ea580c; background: #ffedd5; }
        .warning { color: #ca8a04; background: #fef9c3; }
        .cleared { color: #16a34a; background: #dcfce7; }
    </style>
</head>
<body>
    <div class="alert-box critical">
        <h2>🔴 CRITICAL ALERT</h2>
        <p><strong>Service:</strong> PostgreSQL Database</p>
        <p><strong>Status:</strong> DOWN</p>
        <p><strong>Time:</strong> 2026-03-04 15:30:45 IST</p>
    </div>
    
    <h3>Message</h3>
    <p>Connection failed: Connection refused</p>
    
    <h3>Recommended Actions</h3>
    <ol>
        <li>Check container status: <code>docker ps | grep postgres</code></li>
        <li>View logs: <code>docker logs pas-postgres</code></li>
        <li>Restart if needed: <code>docker restart pas-postgres</code></li>
    </ol>
    
    <hr>
    <p><small>Alert ID: PAS-1234567890 | PAS Engine Monitoring</small></p>
</body>
</html>
```

---

## Configuration Summary

| Option | Best For | Complexity | Cost |
|--------|----------|------------|------|
| SMTP (Gmail/Office365) | Small deployments | Low | Free (limits apply) |
| AWS SES | AWS deployments | Low | Pay per email |
| SendGrid | High reliability | Low | Free tier available |
| Alertmanager | Existing Prometheus setup | Medium | Free |
| Multi-channel | Enterprise | Medium | Varies |

---

## Next Steps to Implement

1. **Choose provider** (recommend SMTP for testing, SendGrid for production)
2. **Add email module** to `app/monitoring/email_alerts.py`
3. **Add environment variables** to docker-compose.yml
4. **Integrate** with `health_alerts.py` 
5. **Test** by stopping a service
6. **Verify** email received

Would you like me to implement any of these options now?
- **GStreamer Dependency Added**: Requires `gstreamer1.0-tools` for custom RTP/Payload broadcasting.
- **Hardware/LED Dependency**: Requires `gpiozero` python library to run the `led_controller.py` daemon natively on the host OS.
