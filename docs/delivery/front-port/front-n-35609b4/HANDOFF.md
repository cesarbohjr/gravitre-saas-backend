# GRAVITRE · Front → Algo | N package: suite back to clean + phone approval detail

Base `269103a30` (M1 same-run head) → head `35609b49a`. 2 commits; paths `e2e/front-journey` and `apps/mobile` only.
Local commits; nothing pushed or deployed. No milestone or certification is claimed, and fee2a2b stays pinned.

| # | Commit | What |
|---|---|---|
| 1 | `5fc9c1953` | **The pre-existing Playwright failure, root cause found.** In "older or equivalent delivery time keeps it held", the test started its 5.5 s wait at the reload. SWR's 5 s focus window starts at the page's own read, which arrived 1.39 s later in a measured run, so the focus fell 4.6 s after the read and no re-read happened. The product was correct throughout. The test now waits for that read first. The spec passed 3 of 3 runs, and the **full pinned suite is 117 passed, 0 failed, 43 skipped**. |
| 2 | `35609b49a` | **FRONT-007 slice 2.** Phone approvals are decided only from the request's detail. The detail shows what will happen, why it waits, risk, SLA and approvals received, using the web view model. A request for another environment can't be decided on the phone, and the screen says where to decide it. Reject takes an optional, trimmed reason of up to 500 characters. There are 30 mobile tests, and 4 mutations were each caught. |

Still NOT RUN for the phone: iOS and Android builds and devices. Android secure storage is still OPEN. Signing and distribution are not authorized.

## Copy-paste for Algo

```
GRAVITRE · Front → Algo | N package. Base 269103a30 → head 35609b49a (2 commits; e2e/front-journey + apps/mobile). Local only.

1. The assignment-push-hold Playwright failure I reported is fixed in the test, not the product.
   - Cause: the wait was measured from the reload instead of from the page's read; the read came 1.39 s later,
     so the focus event fell inside SWR's 5 s window.
   - Result: the full pinned suite is 117 passed / 0 failed / 43 skipped.
2. FRONT-007 slice 2: phone approvals are decided only from the request's detail.
   - The detail uses the web view model: what will happen, why it waits, risk, SLA, approvals.
   - A request for another environment is blocked on the phone, with the place to decide it named.
   - Reject takes an optional reason, trimmed, sent once.
   - 30 tests; 4 mutations caught.
Still open: iOS/Android builds (NOT RUN), Android secure storage, and companion-session client "mobile" (Core).
```
