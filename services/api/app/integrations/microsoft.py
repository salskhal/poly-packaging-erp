"""Microsoft integration boundary: what is implemented, simulated or architecture-only.

Each external system sits behind a small typed interface. The prototype binds the
LOCAL implementations (functional, clearly labelled simulations). The Microsoft
classes below are documented placeholders for the production adapters: every
method raises ``IntegrationNotConfigured`` (HTTP 503). They never return data and
never report success, so nothing in the prototype can be mistaken for a live
Microsoft connection.

Production mapping (docs/microsoft-feasibility.md, section 3):
- MailboxSource      -> Graph GET /users/{mailbox}/mailFolders/inbox/messages/delta
- DocumentSource     -> Graph driveItem search on the SharePoint policy library
- NotificationChannel-> Teams (Workflows webhook / Graph chat message), Graph sendMail
- ErpGateway         -> Dataverse Web API / Dynamics 365 (F&O or Business Central)
Authentication in production: Entra ID app registration with least-privilege
application permissions; user sign-in via OIDC (app roles mapped to RBAC).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol

from app.core.errors import AppError

Status = Literal["implemented", "simulated", "architecture_only"]


class IntegrationNotConfigured(AppError):
    status_code = 503
    code = "INTEGRATION_NOT_CONFIGURED"


class MailboxSource(Protocol):
    def list_messages(self) -> Any: ...
    def get_message(self, message_id: str) -> Any: ...


class DocumentSource(Protocol):
    def search(self, query: str, *, limit: int) -> Any: ...


class NotificationChannel(Protocol):
    def send(self, *, recipient: str, subject: str, body: str) -> Any: ...


class ErpGateway(Protocol):
    def get_record(self, entity: str, record_id: str) -> Any: ...


class _NotConfigured:
    """Base for production adapters that are designed but not connected."""

    system = "Microsoft service"

    def _refuse(self) -> None:
        raise IntegrationNotConfigured(
            f"{self.system} is not connected in this prototype (architecture only). "
            "No request was sent and nothing was changed.")


class GraphMailboxSource(_NotConfigured):
    system = "Outlook via Microsoft Graph"

    def list_messages(self) -> Any:
        self._refuse()

    def get_message(self, message_id: str) -> Any:  # noqa: ARG002
        self._refuse()


class SharePointDocumentSource(_NotConfigured):
    system = "SharePoint via Microsoft Graph"

    def search(self, query: str, *, limit: int) -> Any:  # noqa: ARG002
        self._refuse()


class TeamsNotificationChannel(_NotConfigured):
    system = "Microsoft Teams"

    def send(self, *, recipient: str, subject: str, body: str) -> Any:  # noqa: ARG002
        self._refuse()


class GraphMailNotificationChannel(_NotConfigured):
    system = "Email via Microsoft Graph sendMail"

    def send(self, *, recipient: str, subject: str, body: str) -> Any:  # noqa: ARG002
        self._refuse()


class DataverseErpGateway(_NotConfigured):
    system = "Dynamics 365 / Dataverse"

    def get_record(self, entity: str, record_id: str) -> Any:  # noqa: ARG002
        self._refuse()


@dataclass(frozen=True)
class IntegrationStatus:
    system: str
    status: Status
    prototype_component: str
    production_target: str


INTEGRATIONS: tuple[IntegrationStatus, ...] = (
    IntegrationStatus("PostgreSQL ERP data + deterministic services", "implemented",
                      "app/services/* (procurement, approvals, receipts, BR01-BR07)",
                      "Dynamics 365 / Dataverse via DataverseErpGateway"),
    IntegrationStatus("AI assistant (LangGraph + Ollama qwen3:8b)", "implemented",
                      "app/agents/*", "Same pattern; Azure OpenAI / Foundry optional"),
    IntegrationStatus("Outlook mailbox", "simulated",
                      "app/integrations/mailbox.py (local synthetic sample emails)",
                      "GraphMailboxSource"),
    IntegrationStatus("SharePoint policy library", "simulated",
                      "app/services/documents.py (PostgreSQL full-text search)",
                      "SharePointDocumentSource"),
    IntegrationStatus("Teams / email notifications", "simulated",
                      "outbound_messages rows with status SIMULATED_SENT",
                      "TeamsNotificationChannel, GraphMailNotificationChannel"),
    IntegrationStatus("Power Automate approvals", "simulated",
                      "deterministic Python approval workflow (app/services/approvals.py)",
                      "Optional Power Automate approvals over Dataverse"),
    IntegrationStatus("Microsoft Graph", "architecture_only", "none", "Graph adapters above"),
    IntegrationStatus("Entra ID", "architecture_only",
                      "local Argon2id accounts + server-side session cookie",
                      "OIDC sign-in, app roles mapped to RBAC"),
    IntegrationStatus("Dynamics 365 / Dataverse", "architecture_only", "none",
                      "DataverseErpGateway"),
)
