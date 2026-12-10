# Billing v1 — Plus, the free daily mission, store and Kaspi payments

One entitlement service decides whether a learner has **Plus**. Two ways to pay feed it:

- **Store** (App Store / Google Play) through RevenueCat. The app buys with the RevenueCat SDK after
  `Purchases.logIn(<user id>)`; RevenueCat calls our webhook and we store the entitlement.
- **Kaspi** web checkout. The app creates an order here, opens the checkout page in the browser, and polls
  the order. The real Kaspi adapter waits for the merchant contract and provider choice; until then a
  `dev` checkout provider (development and tests only) shows a local page with a "Pay" button.

Prices (KZT, VAT included): **Plus month 2 990 ₸**, **Plus year 17 990 ₸**.

## Free tier

**Superseded (10 Dec 2026) by daily sets** (`docs/daily-sets-v1.md`, "Limits: one set a day"): a learner
without Plus may do every mission of the **first set** of their level, as often as they like; every later set,
and anything off the path, needs Plus. Every plan opens one new set a day (Asia/Almaty); VIP learners have no
limits. `UYREN_FREE_MISSIONS_PER_DAY` and `UYREN_PLUS_WRITING_PER_DAY` are gone; `/v1/billing/status` still sends
`quota`, with no limit, so older app builds never block a mission themselves. What follows describes the
earlier daily count, kept for the claim mechanics, which are unchanged.

~~A learner without Plus may do **1 mission per day** (Kazakhstan day, Asia/Almaty, UTC+5), setting
`UYREN_FREE_MISSIONS_PER_DAY`. A mission counts from the learner's **first turn**, on the day of that turn, so a
mission dropped before the learner spoke costs nothing. A mission cut off before it finished (lost connection)
may be tried again that day — at most 3 tries in all, sharing one slot — until one of them finishes; a finished
mission is not replayed for free. Everything else waits until midnight or Plus.~~

The socket checks when a mission starts (read only; if the check itself fails the mission goes on) and
**claims** the slot at the first `turn_start`: the learner row is locked, the set gate is asked and
the run is stamped `counted_at` in one transaction, so two sockets opened together cannot both be spoken. A
claim that fails (database error) ends the mission with `internal_error` rather than give it away. A refused
mission closes the socket with:

| Code | Close | Meaning |
|---|---|---|
| `quota_exceeded` | 4402 | The free mission for today is used; show the Plus offer |

The light grading for free missions (architecture doc) is not yet applied: the stub grader is already light.

## `GET /v1/billing/status`

```json
{
  "plan": "free",
  "plus": null,
  "quota": {"daily_limit": 1, "used_today": 0, "remaining": 1, "retry_open": false,
            "resets_at": "2026-11-18T19:00:00+00:00"},
  "store_subscription": false,
  "offers": [
    {"product": "plus_month", "price_kzt": 2990, "period": "month"},
    {"product": "plus_year", "price_kzt": 17990, "period": "year"}
  ],
  "checkout": {"kaspi": true}
}
```

With Plus: `"plan": "plus"`, `"plus": {"source": "store"|"kaspi"|"promo", "product": "plus_month"|"plus_year",
"expires_at": "…"}` (the entitlement that lasts longest) and `"quota": {"daily_limit": null, "used_today": N,
"remaining": null, "resets_at": "…"}`. `checkout.kaspi` is false when no checkout provider is configured. `quota.retry_open` is true when a mission
cut off today may still be tried again (the app should then let the learner start and leave the decision to
the socket). `store_subscription` is true while an App Store / Google Play subscription has not ended, even if
a longer Kaspi entitlement is the one shown — the app warns before account deletion.

## Kaspi orders

`POST /v1/billing/kaspi/orders` `{"product": "plus_month"}` → **201**

```json
{"order_id": "uuid", "product": "plus_month", "amount_kzt": 2990, "status": "pending",
 "checkout_url": "https://…", "created_at": "…", "expires_at": "…", "paid_at": null}
```

`GET /v1/billing/kaspi/orders/{order_id}` → the same object without `checkout_url`. Only the owner sees an
order (others get 404). `status`: `pending` → `paid`; a pending order older than 30 minutes reads `expired`
(a payment that still arrives later is honoured — the money was taken).

A paid order adds 30 days (month) or 365 days (year) of Plus, starting when the learner's current prepaid
Plus (Kaspi, promo) ends, or now, so paying early never loses days. It never queues behind a store
subscription, which renews or ends on its own. A real provider adapter must check the provider's signature and
that the amount paid matches the order before marking it paid.

Errors: `checkout_unavailable` 503 (no provider), `too_many_orders` 429 (more than 10 orders in an hour),
`too_many_pending_orders` 429 (3 unexpired orders already wait for payment; both caps are checked under a lock on
the learner, so parallel requests cannot pass them),
`validation_error` 422 (unknown product), `not_found` 404.

Development provider (`UYREN_CHECKOUT_PROVIDER=dev`, refused in prod): `checkout_url` is
`{UYREN_PUBLIC_BASE_URL}/v1/billing/dev/checkout/{order_id}`, an HTML page whose button posts to
`/v1/billing/dev/checkout/{order_id}/pay`. Both routes exist only when the dev provider is on.

## RevenueCat webhook

`POST /v1/billing/webhooks/revenuecat` with `Authorization: Bearer <UYREN_REVENUECAT_WEBHOOK_SECRET>` (the value
set in the RevenueCat dashboard). Without the secret configured the route answers 404.

- Wrong or missing Authorization → 401. A body without `event.id`/`event.type` → 400; over 64 KB → 413.
  An empty secret counts as unset; prod needs at least 32 characters.
- Only billing fields are stored (ids, type, times, product, environment, store, transaction ids, reasons) —
  never app user ids, aliases or subscriber attributes.
- `SANDBOX` events grant Plus only while `UYREN_REVENUECAT_ACCEPT_SANDBOX` is true. The default is **false**;
  turn it on only while App Review tests purchases (it buys in the sandbox) — the API logs a warning at startup
  in prod while it is on — and off again afterwards, so TestFlight testers do not get real Plus.
- Every accepted event is stored once by `event.id` (RevenueCat retries reuse it); a repeat → 200, no change.
- The learner is the first of `app_user_id`, `original_app_user_id`, `aliases` that is a known user id.
  Unknown learner, `TEST`, `TRANSFER` and other types we do not act on → 200 and stored only.
- One entitlement per `original_transaction_id` (source `store`). The product maps by its id containing
  `year`/`annual` → `plus_year`, else `plus_month`.
- `INITIAL_PURCHASE`, `RENEWAL`, `UNCANCELLATION`, `PRODUCT_CHANGE`, `NON_RENEWING_PURCHASE`,
  `SUBSCRIPTION_EXTENDED`, `TEMPORARY_ENTITLEMENT_GRANT`, `REFUND_REVERSED` → access until `expiration_at_ms`
  (a null expiry — lifetime — is not a product we sell: stored, grants nothing).
- `EXPIRATION` → access ends at `expiration_at_ms` (or now).
- `CANCELLATION` with `cancel_reason` `CUSTOMER_SUPPORT` (refund) → access ends now. Other cancellations only
  stop renewal: access stays until the period ends.
- `BILLING_ISSUE`, `SUBSCRIPTION_PAUSED` → no change (expiry handles it).
- Events older (`event_timestamp_ms`) than the last one applied to that entitlement are stored, not applied.
  A refund or expiry that arrives before its purchase is applied when the purchase arrives.
- Events for deleted learners are stored without a learner and grant nothing.

## Account deletion

Purging a learner deletes their entitlements and stored webhook events. Kaspi orders stay as accounting
records (user id, product, amount, dates; no personal data). A store subscription is not cancelled by
deleting the account — the app tells the learner to cancel it in the App Store / Google Play first.
