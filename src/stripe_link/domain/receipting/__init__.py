"""Customer receipts: every confirmed payment becomes a durable receipt obligation (plans/CUSTOMER_RECEIPTS.md).

Layout, by concern rather than by layer:

  writes.py   -- the write vocabulary (Put / Check, each with an expectation). Pure; the repository executes it.
  model.py    -- keys, payments, snapshots, queue timing. Pure business rules, no I/O.
  service.py  -- the use cases (record a checkout, an upsell attempt, finalize, deliver, recover, sweep),
                 written against the `ReceiptStore` protocol so they run against an in-memory store in tests.

The DynamoDB implementation of `ReceiptStore` lives in `stripe_link/repositories/receipts.py`. This domain owns
the receipts table: nothing else writes it.
"""
