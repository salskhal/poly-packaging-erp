"""All ORM models; importing this package registers every table on Base.metadata."""

from app.models.auth import UserAccount, UserSession
from app.models.base import Base
from app.models.inventory import InventoryBalance, InventoryMovement
from app.models.master import Customer, Department, Employee, Product, RawMaterial, Vendor
from app.models.platform import (
                                 AuditEvent,
                                 Document,
                                 DocumentChunk,
                                 IdempotencyRecord,
                                 Notification,
                                 OutboundMessage,
)
from app.models.procurement import (
                                 ApprovalPolicy,
                                 ApprovalStep,
                                 DepartmentApprover,
                                 GoodsReceipt,
                                 PurchaseOrder,
                                 PurchaseRequest,
)
from app.models.sales import CustomerInvoice, ProductionOrder, SalesOrder

__all__ = [
    "Base", "UserAccount", "UserSession", "InventoryBalance", "InventoryMovement", "Customer",
    "Department", "Employee", "Product", "RawMaterial", "Vendor", "AuditEvent", "Document",
    "DocumentChunk", "IdempotencyRecord", "Notification", "OutboundMessage", "ApprovalPolicy",
    "ApprovalStep", "DepartmentApprover", "GoodsReceipt", "PurchaseOrder", "PurchaseRequest",
    "CustomerInvoice", "ProductionOrder", "SalesOrder",
]
