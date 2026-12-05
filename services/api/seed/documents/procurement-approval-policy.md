---
doc_id: POL-PROC-001
title: Procurement and Purchase Approval Policy
doc_type: policy
classification: INTERNAL
effective_date: 2026-01-01
provenance: synthetic_supplement - fictional prototype policy derived from workbook rules BR01-BR04 and BR06. Not a Stallion or Poly Packaging document.
---
# Procurement and Purchase Approval Policy

## Purpose
Every purchase of raw materials starts as a purchase request (PR). A purchase order (PO) is issued only after every required approval has been recorded.

## Approval thresholds
- Requests up to AED 25,000 require department manager approval (BR01).
- Requests above AED 25,000 and up to AED 100,000 require department manager and finance manager approval, in that order (BR02).
- Requests above AED 100,000 additionally require a senior approver (BR03). If no senior approver is configured the request is held in an "Approval Blocked" state; it is never approved automatically.

## Department manager routing
A request is routed to the requester's department manager. Departments without a designated manager are routed to the Procurement department manager. Nobody may approve their own request, and system administrators never approve financial transactions.

## Vendors
Purchase requests may only be raised against vendors whose status is Active (BR04). Requests for inactive vendors are blocked until Procurement reactivates or replaces the vendor.

## Duplicate requests
A request with the same requester, vendor, material and quantity as a request raised in the previous 24 hours, or as a request that is still open, is flagged for review and not created (BR06 and its documented extension).
