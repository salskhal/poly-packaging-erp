---
doc_id: POL-INV-001
title: Inventory Replenishment Policy
doc_type: policy
classification: INTERNAL
effective_date: 2026-01-01
provenance: synthetic_supplement - fictional prototype policy derived from workbook rule BR05 and approved decision D1. Not a Stallion or Poly Packaging document.
---
# Inventory Replenishment Policy

## Reorder levels
Each raw material has a material-level reorder level in the material master. A material whose on-hand quantity is below that level is flagged as low stock (BR05). Warehouse-level minimum quantities are shown for information.

## Inbound cover
A low-stock material is classified as covered when on-hand stock plus the known outstanding quantity of open purchase orders reaches the reorder level. If an open purchase order exists but its outstanding quantity is unknown, the shortage is reported as "inbound quantity unconfirmed" and is not treated as covered. Otherwise the shortage is uncovered and needs a purchase request.

## Stock changes
Stock increases only when goods are received against a purchase order. Approving a request or issuing a purchase order does not change stock.
