# BRD — Inventory Reorder Alerts (v1)

## 1. Purpose
Warehouse staff discover stock-outs too late. This initiative adds automated low-stock
alerts and a simple dashboard so staff can reorder before items run out.

## 2. Technical Solution
The integration work, in plain terms:

- **TS1 — Nightly stock check.** Each night, scan inventory levels and flag any item
  below its reorder threshold.
- **TS2 — Alert email digest.** Email the purchasing team one digest listing all flagged
  items with current quantity and threshold.
- **TS3 — Low-stock dashboard.** Show staff a dashboard table of flagged items, sortable
  by quantity, that refreshes on load.
- **TS4 — Threshold editor.** Let a manager edit an item's reorder threshold inline and
  save it, with validation that the threshold is a non-negative number.
- **TS5 — CSV export.** Let staff export the current flagged-items list as a CSV file.

## 3. Systems Involved
- Web front end (React)
- Inventory API service (Python)
- Inventory database
- Scheduled job runner
- SMTP service

## 4. Test Cases
- TC1: An item one unit below threshold is flagged; one at threshold is not.
- TC2: The digest email lists every flagged item with quantity and threshold.
- TC3: The dashboard renders flagged items and sorts by quantity ascending/descending.
- TC4: Saving a negative threshold is rejected; a valid value persists.
- TC5: Export produces a CSV whose rows match the flagged list.

## 5. Dependencies
- Read access to the inventory database.
- A scheduler able to trigger the nightly job.
- SMTP credentials for the purchasing distribution list.

## 6. Assumptions
- Thresholds are seeded per item already.
- One warehouse / single region for v1.
- Daily (not real-time) checking is acceptable for v1.
