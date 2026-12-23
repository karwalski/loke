# MK4.10 — story evidence

Full text of the Done rows of epic MK4.10, moved verbatim from [epics-and-stories.md](../../epics-and-stories.md)
on 2026-12-24. The backlog holds each row's ID, size, status and one-line summary; what was built,
measured and verified is here. Dated text describes the tree on its date.

## MK4.10.2

Status: **Done**

<!-- begin MK4.10.2 -->
**Advanced type cascade** — Detection order (most specific first): (1) PII by column name (email/phone/name/ssn/dob/address/medicare), (2) Email by regex, (3) Phone by regex, (4) URL by regex, (5) Currency (\.NN pattern), (6) Percentage (NN.N% pattern), (7) ID/key (unique values = row count, often first column), (8) Boolean, (9) Datetime (ISO, AU dd/mm/yyyy, US mm/dd/yyyy, timestamps), (10) Integer (no decimal), (11) Float (has decimal), (12) Categorical (low cardinality text), (13) Free text (high cardinality text, long values). Each type stores relevant stats (e.g., currency: min/max/sum, datetime: range, ID: uniqueness %).
<!-- end MK4.10.2 -->
