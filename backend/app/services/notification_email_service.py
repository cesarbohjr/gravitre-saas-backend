"""Transactional notification emails (platform SMTP with org connector fallback)."""
from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from app.config import Settings
from app.connectors.email import MailMayHaveGone, send_email_smtp
from app.connectors.repository import get_connector_by_type, get_decrypted_secret
from app.public_urls import PRODUCTION_APP_URL, normalize_public_url
from app.services.branding_service import get_org_branding

logger = logging.getLogger(__name__)

EMAIL_PREF_KEYS: dict[str, str] = {
    "run_completed": "email_run_completed",
    "run_failed": "email_run_failed",
    "assignment_completed": "email_assignment_completed",
    "trial_ending": "email_trial_ending",
    "payment_failed": "email_payment_failed",
}

GRAVITRE_PRIMARY = "#0B8A5C"
GRAVITRE_ACCENT = "#19C37D"
GRAVITRE_HEADER = "#0B0C0C"
GRAVITRE_SLATE = "#0F172A"
# Colours the settings page saved before anyone chose one: not a workspace's own brand.
_UNCHANGED_DEFAULTS = {GRAVITRE_SLATE, "#0091FF"}
_HEX_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


@dataclass(frozen=True)
class EmailBrandContext:
    brand_name: str
    logo_url: str
    primary_color: str
    accent_color: str
    hide_powered_by: bool
    app_base_url: str


def format_readable_text(raw: str | None, max_len: int = 600) -> str:
    if not raw or not str(raw).strip():
        return ""
    text = str(raw).strip()
    text = re.sub(r"```[\s\S]*?```", " ", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        return f"{text[: max_len - 1]}…"
    return text


def extract_next_steps(
    subtasks: list[dict[str, Any]],
    final_recommendation: str | None,
) -> list[str]:
    steps: list[str] = []
    seen: set[str] = set()
    for row in subtasks:
        result = row.get("result")
        if not isinstance(result, dict):
            continue
        for key in ("recommended_actions", "recommendedActions"):
            actions = result.get(key)
            if isinstance(actions, list):
                for action in actions:
                    if isinstance(action, str) and action.strip():
                        cleaned = format_readable_text(action, 200)
                        if cleaned and cleaned not in seen:
                            seen.add(cleaned)
                            steps.append(cleaned)
        single = result.get("recommendedAction") or result.get("recommended_action")
        if isinstance(single, str) and single.strip():
            cleaned = format_readable_text(single, 200)
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                steps.append(cleaned)
    if final_recommendation:
        cleaned = format_readable_text(final_recommendation, 200)
        if cleaned and cleaned not in seen:
            steps.append(cleaned)
    return steps[:5]


def resolve_user_email(client: Any, org_id: str, user_id: str) -> str | None:
    if not user_id:
        return None
    try:
        response = (
            client.table("users")
            .select("email")
            .eq("id", user_id)
            .eq("org_id", org_id)
            .limit(1)
            .execute()
        )
        if response.data:
            email = str(response.data[0].get("email") or "").strip()
            if email:
                return email
        # Most callers pass the auth UID (organization_members.user_id), which
        # public.users stores as auth_user_id rather than id. auth_user_id is
        # unique, and public.users.org_id is only the person's home org.
        response = (
            client.table("users")
            .select("email")
            .eq("auth_user_id", user_id)
            .limit(1)
            .execute()
        )
        if response.data:
            email = str(response.data[0].get("email") or "").strip()
            if email:
                return email
    except Exception as exc:  # noqa: BLE001
        logger.warning("resolve_user_email failed user_id=%s: %s", user_id, exc)
    return None


def email_notifications_enabled(
    client: Any,
    org_id: str,
    user_id: str,
    notification_type: str,
) -> bool:
    pref_key = EMAIL_PREF_KEYS.get(notification_type, f"email_{notification_type}")
    try:
        response = (
            client.table("notification_preferences")
            .select("preferences")
            .eq("org_id", org_id)
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        if not response.data:
            return True
        preferences = response.data[0].get("preferences") or {}
        if not isinstance(preferences, dict):
            return True
        if pref_key not in preferences:
            return True
        return bool(preferences.get(pref_key))
    except Exception as exc:  # noqa: BLE001
        logger.warning("email preference lookup failed user_id=%s: %s", user_id, exc)
        return True


def _app_base_url(settings: Settings) -> str:
    base = normalize_public_url(settings.public_app_url, fallback=PRODUCTION_APP_URL)
    return base.rstrip("/")


def _normalize_hex(value: Any, fallback: str) -> str:
    raw = str(value or "").strip()
    if not _HEX_RE.match(raw):
        return fallback.upper()
    if len(raw) == 4:
        return f"#{raw[1]}{raw[1]}{raw[2]}{raw[2]}{raw[3]}{raw[3]}".upper()
    return raw.upper()


def _absolute_asset_url(base_url: str, value: str | None) -> str | None:
    if not value or not str(value).strip():
        return None
    raw = str(value).strip()
    parsed = urlparse(raw)
    if parsed.scheme in {"http", "https"}:
        return raw
    if raw.startswith("//"):
        return f"https:{raw}"
    if raw.startswith("/"):
        return f"{base_url}{raw}"
    return f"{base_url}/{raw.lstrip('/')}"


def _platform_email_brand(settings: Settings, app_base_url: str) -> EmailBrandContext:
    brand_name = (settings.notification_email_brand_name or "Gravitre").strip() or "Gravitre"
    logo_override = (settings.notification_email_logo_url or "").strip()
    logo_url = _absolute_asset_url(app_base_url, logo_override) or f"{app_base_url}/icon-192x192.png"
    primary = _normalize_hex(settings.notification_email_primary_color or GRAVITRE_PRIMARY, GRAVITRE_PRIMARY)
    accent = _normalize_hex(settings.notification_email_accent_color or GRAVITRE_ACCENT, GRAVITRE_ACCENT)
    return EmailBrandContext(
        brand_name=brand_name,
        logo_url=logo_url,
        primary_color=primary,
        accent_color=accent,
        hide_powered_by=False,
        app_base_url=app_base_url,
    )


def load_org_email_branding(client: Any, org_id: str, settings: Settings) -> EmailBrandContext:
    """Resolve org white-label branding with Gravitre platform defaults as fallback."""
    defaults = _platform_email_brand(settings, _app_base_url(settings))
    org_settings: dict[str, Any] | None = None
    try:
        response = client.table("organizations").select("settings").eq("id", org_id).limit(1).execute()
        if response.data:
            raw = response.data[0].get("settings")
            org_settings = raw if isinstance(raw, dict) else None
    except Exception as exc:  # noqa: BLE001
        logger.warning("load_org_email_branding failed org_id=%s: %s", org_id, exc)

    branding = get_org_branding(org_settings)
    from app.services.msp_branding import apply_inherited_branding

    branding = apply_inherited_branding(client, org_id, org_settings, branding)
    brand_name = str(branding.get("emailFromName") or defaults.brand_name).strip() or defaults.brand_name
    logo_url = _absolute_asset_url(defaults.app_base_url, branding.get("logoUrl")) or defaults.logo_url

    org_primary = branding.get("primaryColor")
    if org_primary and str(org_primary).strip() and str(org_primary).strip().upper() not in _UNCHANGED_DEFAULTS:
        primary_color = _normalize_hex(org_primary, defaults.primary_color)
    else:
        primary_color = defaults.primary_color

    accent_color = defaults.accent_color
    hide_powered_by = bool(branding.get("hidePoweredBy"))

    return EmailBrandContext(
        brand_name=brand_name,
        logo_url=logo_url,
        primary_color=primary_color,
        accent_color=accent_color,
        hide_powered_by=hide_powered_by,
        app_base_url=defaults.app_base_url,
    )


def _platform_smtp_configured(settings: Settings) -> bool:
    return bool(
        settings.notification_email_enabled
        and (settings.notification_smtp_host or "").strip()
        and (settings.notification_smtp_from or "").strip()
    )


def _send_email(
    settings: Settings,
    *,
    to_addr: str,
    subject: str,
    html_body: str,
    client: Any | None = None,
    org_id: str | None = None,
) -> bool:
    if _platform_smtp_configured(settings):
        try:
            send_email_smtp(
                host=settings.notification_smtp_host.strip(),
                port=int(settings.notification_smtp_port or 587),
                username=(settings.notification_smtp_username or "").strip(),
                password=(settings.notification_smtp_password or "").strip(),
                from_addr=settings.notification_smtp_from.strip(),
                to_addr=to_addr,
                subject=subject,
                body=html_body,
                content_type="text/html",
                use_tls=settings.notification_smtp_use_tls,
            )
            return True
        except MailMayHaveGone:  # Not sent again through the workspace's own mail: it could arrive twice.
            logger.warning("platform notification email not confirmed")
            return False
        except Exception as exc:  # noqa: BLE001
            logger.warning("platform notification email failed to=%s: %s", to_addr, exc)

    if client and org_id:
        return _send_via_org_email_connector(
            client,
            settings,
            org_id=org_id,
            to_addr=to_addr,
            subject=subject,
            html_body=html_body,
        )
    return False


def _send_via_org_email_connector(
    client: Any,
    settings: Settings,
    *,
    org_id: str,
    to_addr: str,
    subject: str,
    html_body: str,
) -> bool:
    if settings.disable_connectors:
        return False
    conn = get_connector_by_type(client, org_id, "email")
    if not conn:
        logger.info("swarm completion email skipped: no org email connector org_id=%s", org_id)
        return False
    connector_id = str(conn["id"])
    conn_config = conn.get("config") or {}
    use_tls = conn_config.get("use_tls", True)
    smtp_host = get_decrypted_secret(client, connector_id, "SMTP_HOST", settings, org_id=org_id)
    smtp_port = get_decrypted_secret(client, connector_id, "SMTP_PORT", settings, org_id=org_id)
    smtp_user = get_decrypted_secret(client, connector_id, "SMTP_USERNAME", settings, org_id=org_id)
    smtp_pass = get_decrypted_secret(client, connector_id, "SMTP_PASSWORD", settings, org_id=org_id)
    smtp_from = get_decrypted_secret(client, connector_id, "SMTP_FROM", settings, org_id=org_id)
    if not smtp_host or not smtp_from:
        logger.info("swarm completion email skipped: email connector incomplete org_id=%s", org_id)
        return False
    port = int(smtp_port) if smtp_port else (587 if use_tls else 25)
    try:
        send_email_smtp(
            host=smtp_host,
            port=port,
            username=smtp_user or "",
            password=smtp_pass or "",
            from_addr=smtp_from,
            to_addr=to_addr,
            subject=subject,
            body=html_body,
            content_type="text/html",
            use_tls=use_tls,
        )
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("org email connector send failed org_id=%s: %s", org_id, exc)
        return False


def _header_html(brand: EmailBrandContext, eyebrow: str, headline: str) -> str:
    """Logo, name and headline. Gravitre's own dark bar, or the workspace's colour when it set one."""
    own = brand.primary_color.upper() == GRAVITRE_PRIMARY
    logo_width = 40 if brand.logo_url.endswith("/icon-192x192.png") else 120
    return f"""
                <img src="{html.escape(brand.logo_url)}" alt="{html.escape(brand.brand_name)} logo" width="{logo_width}" style="display:block;max-width:{logo_width}px;height:auto;border:0;border-radius:8px;color:#ffffff;" />
                <div style="margin-top:18px;font-family:'Geist Mono',ui-monospace,Menlo,Consolas,monospace;font-size:11px;letter-spacing:0.12em;text-transform:uppercase;color:{'#cbcbc3' if own else '#ffffff'};">
                  {html.escape(eyebrow)}
                </div>
                <h1 style="margin:6px 0 0;font-size:26px;line-height:1.2;font-weight:600;color:#ffffff;">{html.escape(headline)}</h1>"""


def _header_color(brand: EmailBrandContext) -> str:
    return GRAVITRE_HEADER if brand.primary_color.upper() == GRAVITRE_PRIMARY else brand.primary_color


def build_swarm_completion_email(
    brand: EmailBrandContext,
    *,
    swarm_run_id: str,
    objective: str,
    final_recommendation: str | None,
    final_confidence: float | None,
    decision_method: str,
    next_steps: list[str],
    dissenting_opinions: list[str] | None = None,
) -> tuple[str, str]:
    summary = format_readable_text(final_recommendation, 900) or "Your multi-agent run finished successfully."
    confidence_pct = int(final_confidence * 100) if final_confidence is not None else None
    view_url = f"{brand.app_base_url}/agents/swarm?runId={swarm_run_id}"
    subject = f"{brand.brand_name} · Recommendation ready: {objective[:64]}"
    preheader = format_readable_text(summary, 120) or f"Recommendation ready for: {objective[:80]}"

    steps_html = ""
    if next_steps:
        items = "".join(
            f"""
            <tr>
              <td valign="top" style="width:28px;padding:0 10px 12px 0;">
                <div style="width:24px;height:24px;border-radius:999px;background:{brand.primary_color};color:#ffffff;font-size:12px;font-weight:700;line-height:24px;text-align:center;">
                  {index}
                </div>
              </td>
              <td valign="top" style="padding:0 0 12px;color:#33342f;font-size:14px;line-height:1.55;">
                {html.escape(step)}
              </td>
            </tr>
            """
            for index, step in enumerate(next_steps, start=1)
        )
        steps_html = f"""
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:24px;">
          <tr>
            <td colspan="2" style="padding-bottom:10px;font-size:12px;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:#55564f;">
              Suggested next steps
            </td>
          </tr>
          {items}
        </table>
        """

    dissent_html = ""
    if dissenting_opinions:
        items = "".join(
            f"<li style='margin:0 0 8px;color:#8a5a06;font-size:13px;line-height:1.5;'>{html.escape(format_readable_text(item, 180))}</li>"
            for item in dissenting_opinions[:3]
            if item
        )
        if items:
            dissent_html = f"""
            <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:18px;">
              <tr>
                <td style="border-radius:12px;border:1px dashed #e5c98f;background:#fbf1dc;padding:14px 16px;">
                  <div style="font-size:11px;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:#8a5a06;margin-bottom:8px;">
                    Alternate views
                  </div>
                  <ul style="margin:0;padding-left:18px;">{items}</ul>
                </td>
              </tr>
            </table>
            """

    confidence_chip = ""
    if confidence_pct is not None:
        confidence_chip = f"""
        <td style="padding-right:8px;padding-bottom:8px;">
          <span style="display:inline-block;padding:6px 10px;border-radius:999px;background:#f3fbf7;color:{brand.primary_color};font-size:12px;font-weight:600;border:1px solid #cfe9dc;">
            {confidence_pct}% confidence
          </span>
        </td>
        """

    footer_powered = ""
    if not brand.hide_powered_by:
        footer_powered = f"""
        <tr>
          <td align="center" style="padding:16px 24px 24px;color:#55564f;font-size:11px;line-height:1.5;">
            Sent by {html.escape(brand.brand_name)}{"" if brand.brand_name == "Gravitre" else " with Gravitre"}
          </td>
        </tr>
        """

    html_body = f"""<!DOCTYPE html>
<html lang="en">
  <head>
    <meta http-equiv="Content-Type" content="text/html; charset=UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>{html.escape(subject)}</title>
  </head>
  <body style="margin:0;padding:0;background:#f4f4f1;font-family:Geist,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#141513;">
    <div style="display:none;max-height:0;overflow:hidden;opacity:0;color:transparent;mso-hide:all;">
      {html.escape(preheader)}
    </div>
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f4f4f1;padding:32px 12px;">
      <tr>
        <td align="center">
          <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:600px;">
            <tr>
              <td style="border-radius:16px 16px 0 0;padding:28px;background:{_header_color(brand)};color:#ffffff;">
                {_header_html(brand, "Agent team", "Your agents reached a recommendation")}
              </td>
            </tr>
            <tr>
              <td style="background:#ffffff;border-left:1px solid #e4e4df;border-right:1px solid #e4e4df;padding:28px;">
                <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-bottom:18px;">
                  <tr>
                    <td style="font-size:11px;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:#55564f;padding-bottom:6px;">
                      You asked for
                    </td>
                  </tr>
                  <tr>
                    <td style="font-size:17px;line-height:1.45;font-weight:600;color:#141513;">
                      {html.escape(objective)}
                    </td>
                  </tr>
                </table>

                <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-bottom:8px;">
                  <tr>
                    {confidence_chip}
                  </tr>
                </table>

                <table role="presentation" width="100%" cellspacing="0" cellpadding="0">
                  <tr>
                    <td style="border-radius:16px;background:#f7f7f4;border:1px solid #e4e4df;padding:18px;">
                      <div style="font-size:11px;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:{brand.primary_color};margin-bottom:8px;">
                        Recommendation
                      </div>
                      <div style="font-size:16px;line-height:1.65;color:#141513;">
                        {html.escape(summary)}
                      </div>
                    </td>
                  </tr>
                </table>

                {steps_html}
                {dissent_html}

                <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-top:28px;">
                  <tr>
                    <td align="center">
                      <a href="{html.escape(view_url)}" style="display:inline-block;background:{brand.primary_color};color:#ffffff;text-decoration:none;padding:14px 24px;border-radius:10px;font-size:14px;font-weight:600;">
                        View the full result
                      </a>
                    </td>
                  </tr>
                </table>
              </td>
            </tr>
            <tr>
              <td style="background:#ffffff;border:1px solid #e4e4df;border-top:0;border-radius:0 0 16px 16px;">
                {footer_powered}
              </td>
            </tr>
          </table>
        </td>
      </tr>
    </table>
  </body>
</html>"""
    return subject, html_body


def send_swarm_completion_email(
    client: Any,
    settings: Settings,
    *,
    org_id: str,
    user_id: str,
    swarm_run_id: str,
    objective: str,
    final_recommendation: str | None,
    final_confidence: float | None,
    decision_method: str,
    subtasks: list[dict[str, Any]],
    dissenting_opinions: list[str] | None = None,
) -> bool:
    if not settings.notification_email_enabled:
        return False
    if not email_notifications_enabled(client, org_id, user_id, "run_completed"):
        return False
    to_addr = resolve_user_email(client, org_id, user_id)
    if not to_addr:
        logger.info("swarm completion email skipped: no user email user_id=%s", user_id)
        return False

    brand = load_org_email_branding(client, org_id, settings)
    next_steps = extract_next_steps(subtasks, final_recommendation)
    subject, html_body = build_swarm_completion_email(
        brand,
        swarm_run_id=swarm_run_id,
        objective=objective,
        final_recommendation=final_recommendation,
        final_confidence=final_confidence,
        decision_method=decision_method,
        next_steps=next_steps,
        dissenting_opinions=dissenting_opinions,
    )
    sent = _send_email(
        settings,
        to_addr=to_addr,
        subject=subject,
        html_body=html_body,
        client=client,
        org_id=org_id,
    )
    if sent:
        logger.info(
            "swarm completion email sent swarm_run_id=%s user_id=%s brand=%s",
            swarm_run_id,
            user_id,
            brand.brand_name,
        )
    return sent


def _simple_completion_email(
    brand: EmailBrandContext,
    *,
    subject_prefix: str,
    headline: str,
    summary: str,
    view_url: str,
    cta_label: str,
) -> tuple[str, str]:
    subject = f"{brand.brand_name} · {subject_prefix}"
    html_body = f"""<!DOCTYPE html>
<html lang="en"><body style="margin:0;padding:24px;font-family:Geist,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:#f4f4f1;color:#141513;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #e4e4df;border-radius:16px;">
    <tr><td style="padding:24px;background:{_header_color(brand)};color:#fff;border-radius:16px 16px 0 0;">{_header_html(brand, brand.brand_name, headline)}
    </td></tr>
    <tr><td style="padding:24px;">
      <p style="margin:0 0 20px;font-size:15px;line-height:1.6;color:#33342f;">{html.escape(summary)}</p>
      <a href="{html.escape(view_url)}" style="display:inline-block;background:{brand.primary_color};color:#fff;text-decoration:none;padding:12px 18px;border-radius:10px;font-weight:600;">{html.escape(cta_label)}</a>
    </td></tr>
  </table>
</body></html>"""
    return subject, html_body


# Terminal statuses that are not failures for preference routing.
_NON_FAILED_STATUSES = frozenset(
    {"completed", "verification_inconclusive", "partial_success", "flagged_for_review"}
)


def send_workflow_completion_email(
    client: Any,
    settings: Settings,
    *,
    org_id: str,
    user_id: str,
    run_id: str,
    workflow_name: str,
    final_status: str,
) -> bool:
    if not settings.notification_email_enabled:
        return False
    status = str(final_status or "").strip().lower()
    pref_type = "run_completed" if status in _NON_FAILED_STATUSES else "run_failed"
    if not email_notifications_enabled(client, org_id, user_id, pref_type):
        return False
    to_addr = resolve_user_email(client, org_id, user_id)
    if not to_addr:
        return False
    brand = load_org_email_branding(client, org_id, settings)
    view_url = f"{brand.app_base_url}/runs/{run_id}"
    if status == "completed":
        summary = f"Workflow “{workflow_name}” finished, and its changes are confirmed in the source systems."
        headline = "Workflow completed"
        prefix = "Workflow complete"
    elif status == "verification_inconclusive":
        summary = (
            f"Workflow “{workflow_name}” ran, but Gravitre could not confirm every change in the "
            "source systems. Review the run to see which steps are unconfirmed."
        )
        headline = "Workflow ran, changes unconfirmed"
        prefix = "Workflow needs a check"
    elif status == "partial_success":
        summary = f"Workflow “{workflow_name}” finished with some steps failing. Review the run for details."
        headline = "Workflow partly completed"
        prefix = "Workflow partly completed"
    elif status == "flagged_for_review":
        summary = f"Workflow “{workflow_name}” finished, but its results were flagged for review."
        headline = "Workflow flagged for review"
        prefix = "Workflow flagged"
    elif status == "cancelled":
        summary = f"Workflow “{workflow_name}” was cancelled."
        headline = "Workflow cancelled"
        prefix = "Workflow cancelled"
    else:
        summary = f"Workflow “{workflow_name}” failed. Review the run for step-level errors."
        headline = "Workflow failed"
        prefix = "Workflow failed"
    subject, html_body = _simple_completion_email(
        brand,
        subject_prefix=prefix,
        headline=headline,
        summary=summary,
        view_url=view_url,
        cta_label="View run details",
    )
    return _send_email(
        settings,
        to_addr=to_addr,
        subject=subject,
        html_body=html_body,
        client=client,
        org_id=org_id,
    )


def send_assignment_completion_email(
    client: Any,
    settings: Settings,
    *,
    org_id: str,
    user_id: str,
    job_id: str,
    task_title: str,
    requires_approval: bool,
    final_status: str = "completed",
) -> bool:
    if not settings.notification_email_enabled:
        return False
    if not email_notifications_enabled(client, org_id, user_id, "assignment_completed"):
        return False
    to_addr = resolve_user_email(client, org_id, user_id)
    if not to_addr:
        return False
    brand = load_org_email_branding(client, org_id, settings)
    view_url = f"{brand.app_base_url}/assignments/{job_id}"
    if requires_approval:
        summary = f"Assignment “{task_title}” is ready for your review and approval."
        headline = "Assignment needs approval"
    else:
        status = str(final_status or "completed").strip().lower()
        summary, headline = {
            "completed": (f"Assignment “{task_title}” completed, and its changes are confirmed.", "Assignment completed"),
            "verification_inconclusive": (
                f"Assignment “{task_title}” finished, but Gravitre could not confirm every change it made. "
                "Open it to review.",
                "Assignment finished, changes unconfirmed",
            ),
            "partial_success": (
                f"Assignment “{task_title}” finished with some steps failing. Open it to review.",
                "Assignment partly completed",
            ),
            "flagged_for_review": (f"Assignment “{task_title}” was flagged for review.", "Assignment flagged"),
            "cancelled": (f"Assignment “{task_title}” was cancelled.", "Assignment cancelled"),
        }.get(status, (f"Assignment “{task_title}” failed. Open it for details.", "Assignment failed"))
    subject, html_body = _simple_completion_email(
        brand,
        subject_prefix="Assignment update",
        headline=headline,
        summary=summary,
        view_url=view_url,
        cta_label="Open assignment",
    )
    return _send_email(
        settings,
        to_addr=to_addr,
        subject=subject,
        html_body=html_body,
        client=client,
        org_id=org_id,
    )


def send_marketplace_install_email(
    client: Any,
    settings: Settings,
    *,
    org_id: str,
    user_id: str,
    asset_title: str,
    asset_type: str,
    view_path: str,
) -> bool:
    if not settings.notification_email_enabled:
        return False
    if not email_notifications_enabled(client, org_id, user_id, "system"):
        return False
    to_addr = resolve_user_email(client, org_id, user_id)
    if not to_addr:
        return False
    brand = load_org_email_branding(client, org_id, settings)
    path = view_path if str(view_path).startswith("/") else f"/{view_path}"
    view_url = f"{brand.app_base_url.rstrip('/')}{path}"
    type_label = (asset_type or "asset").replace("_", " ")
    subject, html_body = _simple_completion_email(
        brand,
        subject_prefix="Marketplace install",
        headline=f"{asset_title} is ready",
        summary=(
            f"Your {type_label} “{asset_title}” was installed into {brand.brand_name}. "
            "Agents, workflows, and knowledge from this pack are now available in your workspace."
        ),
        view_url=view_url,
        cta_label="Open in Gravitre",
    )
    return _send_email(
        settings,
        to_addr=to_addr,
        subject=subject,
        html_body=html_body,
        client=client,
        org_id=org_id,
    )


def send_notice_email(
    client: Any,
    settings: Settings,
    *,
    org_id: str,
    user_id: str,
    headline: str,
    summary: str,
    view_path: str,
    cta_label: str = "Open in Gravitre",
) -> bool:
    """Plain branded notice (past-due approvals, source alerts, weekly summary)."""
    if not settings.notification_email_enabled:
        return False
    to_addr = resolve_user_email(client, org_id, user_id)
    if not to_addr:
        return False
    brand = load_org_email_branding(client, org_id, settings)
    path = view_path if view_path.startswith("/") else f"/{view_path}"
    subject, html_body = _simple_completion_email(
        brand,
        subject_prefix=headline,
        headline=headline,
        summary=summary,
        view_url=f"{brand.app_base_url}{path}",
        cta_label=cta_label,
    )
    return _send_email(
        settings,
        to_addr=to_addr,
        subject=subject,
        html_body=html_body,
        client=client,
        org_id=org_id,
    )
