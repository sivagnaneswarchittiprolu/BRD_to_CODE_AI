# BRD — Customer Support Portal (v1)

## 1. Purpose
Support agents track tickets in spreadsheets today, which is slow and error-prone.
This initiative delivers a lightweight web portal where customers raise tickets and
agents manage them, replacing the manual spreadsheet process.

## 2. Technical Solution
The integration work, in plain terms:

- **TS1 — Customer sign-in.** Let a customer sign in with email and password. Store
  passwords securely (hashed) and keep the session valid for 30 minutes.
- **TS2 — Ticket submission form.** Give a signed-in customer a form with a subject
  and a description. Keep the submit button disabled until both fields are filled, and
  show a success toast once the ticket is saved.
- **TS3 — Ticket list with pagination.** Show agents a list of tickets, 20 per page,
  newest first, with an empty state when there are none.
- **TS4 — Ticket search.** Let agents search tickets by keyword. The search box must
  not send a request on every keystroke.
- **TS5 — Email on new ticket.** When a ticket is created, email the support inbox the
  subject, description, and the customer's email.
- **TS6 — Rate-limit submissions.** Allow a customer at most 5 ticket submissions per
  minute; reject the 6th with a clear error.

## 3. Systems Involved
- Web front end (React single-page app)
- Portal API service (Python)
- Relational database for tickets and users
- Transactional email / SMTP service
- Authentication / session store

## 4. Test Cases
- TC1: Invalid credentials are rejected; a valid sign-in starts a session that expires
  after 30 minutes.
- TC2: Submit stays disabled until subject and description are both non-empty; a toast
  appears on success.
- TC3: With 45 tickets, page 1 shows 20 newest; paging reaches page 3; empty DB shows
  the empty state.
- TC4: Typing in search fires at most one request after input settles, not per keystroke.
- TC5: Creating a ticket sends one email containing subject, description, customer email.
- TC6: The 6th submission within a minute from one customer is rejected with an error.

## 5. Dependencies
- SMTP credentials for the support inbox.
- The users and tickets database schema is provisioned.
- Shared UI component library is available to the front end.

## 6. Assumptions
- Customers already have accounts; account creation is out of scope for v1.
- English-only UI for v1.
- Expected load is under 50 concurrent agents.
