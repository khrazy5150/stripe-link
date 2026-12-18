# P5: Stripe never duplicates (DEV, TEST mode, 2026-12-17)

Two things, both on the DEV tenant's connected account in **test mode**, with the pinned API version
(2024-06-20). No checkout session and no payment was made. Stripe ids are left out.

## 1. What Stripe does (probe, before the sync was changed)

Plan §14.9 marked these "not yet verified". They decided how the sync reconciles.

| Question | Answer |
|---|---|
| Does an archived price keep its `lookup_key`? | Yes. |
| Does listing by `lookup_keys[]` find an archived price? | Yes (with no `active` filter). |
| Can a second price be created with a `lookup_key` an archived price holds? | No: refused, "already uses this `lookup_key`". |
| Can an archived price be made active again? | Yes. |
| A product created with a custom `id`, created again with the same id? | Refused: 400 "Product already exists.", with no error code. |
| A deleted custom product id, created again? | Allowed. |
| Updating an id that never existed? | 404 `resource_missing`. |

So: the Stripe product id is ours (`jb_<product_id>`), a second create cannot make a second product, and
the first one is adopted after its metadata is checked. Each price carries a `lookup_key` built from our
price id and its terms; a refused create is answered by finding that price and adopting it, reactivating
it if it had been archived.

## 2. A lost answer, then a retry (after the change, on the deployed DEV stack)

One product, "P5 sync check (DEV TEST)", with three prices (standard, sale, flash sale), saved through
`POST /products`, which starts the sync.

| Step | Junior Bay | Stripe |
|---|---|---|
| First sync | success; Stripe product id is `jb_<product_id>` | 1 product, 3 prices, 3 active |
| **The answer is lost**: the document is saved again as it was before any Stripe id was recorded (what a sync that timed out after Stripe succeeded leaves behind), and the sync runs again | success; **the same Stripe product and the same three Stripe prices** are recorded | 1 product, 3 prices, 3 active |
| The ids are lost again and **three syncs are started at once** | all three answer 200; the same ids again | 1 product, 3 prices, 3 active |

**One Stripe product, one price per price.** The unit tests for the same paths, with the answers Stripe
gave above, are `tests/test_product_sync_no_duplicates.py`.
