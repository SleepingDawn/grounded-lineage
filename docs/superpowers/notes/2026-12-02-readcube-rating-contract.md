# ReadCube rating contract (Task 8 findings)

Date: 2026-12-02. Frontend version seen: 5.4.27 (readcube-mcp pins 5.4.24).
Method: the readcube-mcp `docs/reverse-engineering-report.md` method — public
`https://app.readcube.com/` HTML → `main-6UKTDMG4.js` → explicitly referenced
`chunk-*.js` only; files searched as text, never executed. No new endpoint was
guessed or probed.

## Stored value

Observed with `readcube_get_paper` on the personal-library item
`07a79925-2c7a-4e96-85ae-b0b17ee741a4` (MACE, arXiv 2206.07697) after the user
set 3 stars in the app:

- key: `user_data.rating`
- value: `3` (JSON integer)
- unrated items: the key is absent (seen earlier on unrated items)
- range: integers 1–5. The star widget `rcp-stars-rating` has
  `stars=[1,2,3,4,5]` and emits the clicked integer; there are no half stars.
  Clicking the current value emits `null` (clears the rating).

## Write call

There is no dedicated rating endpoint (no `set_rating`/`setRating` request in
any chunk). Every rating control calls the generic item update:

| Step | Code (needle) | Asset, character offset |
|---|---|---|
| list/table/context UI | `setRating(e,n){this.dataItem.update(e.collection_id,e.id,{user_data:{rating:n}})}` | `chunk-5ONMKYQQ.js` 1599467 (2 occurrences) |
| item details panel | `setRating(r){this.dataItem.update(this.item.collection_id,this.item.id,{user_data:{rating:r}})}` | `chunk-5TTBPJGH.js` 407832 |
| data service | `update(e,r,n){return this.api.patch(e,r,n)` | `chunk-HBWHMIBB.js` 2827738 |
| HTTP | ``patch(e,r,n){let a=`${L1.baseUrls.sync}/collections/${e}/items/${r}`;return Ye(this.http.patch(a,{item:n})`` | `chunk-HBWHMIBB.js` 2455167 |
| widget | `this.stars=[1,2,3,4,5],this.ratingChange=new Me}onRateClick(…)` | `chunk-HBWHMIBB.js` 2865565 |
| bulk (not used by us) | `bulkViewSetRating(e,n,i,o=!1){let a=x=>x.map(v=>({id:v.id,user_data:{rating:i}}))` | `chunk-5ONMKYQQ.js` 1229422 |

So a rating write is:

```
PATCH {sync}/collections/{collection_id}/items/{item_id}
body: {"item": {"user_data": {"rating": <1..5>}}}
```

This is the same method, host and path as readcube-mcp's `update_metadata`
(VERIFIED in its ledger, 2026-10-24, for `{item: metadata}` bodies). The app
sends only the `rating` field inside `user_data`, which it could not do if the
server replaced `user_data` wholesale; that implies merge semantics, but this is
inferred from client code and must be confirmed live (readback that notes, tags,
color and flag are unchanged) before the operation is marked VERIFIED.

Asset SHA-256 (as fetched 2026-12-02):

- `chunk-5ONMKYQQ.js` `1ba903d4e95b7370ffd0ead07ceafbe5368bc9f0de3738e26abd846b58a07910`
- `chunk-5TTBPJGH.js` `45ac1f1458b2473367f0861b5054f5da8381e7f385b21329f9dbf897a219a422`
- `chunk-HBWHMIBB.js` `c843094c40bdcd14a9221f703222114eafc1cbe1146881c91c107bc5a3446477`

## Consequences for Task 9

- endpoints.json `set_rating`: `PATCH`, host `sync`,
  path `/collections/{collection_id}/items/{item_id}`,
  body_contract `{item:{user_data:{rating:1..5}}}`, response_key `item`,
  `evidence: SOURCE_CONFIRMED`, `verification: UNVERIFIED`, source as above.
- `client.set_rating` accepts only `int` 1–5 (rejects `bool`, `null`, 0, 6,
  floats). We never clear or lower a rating, so `null` is not needed.
- `verify_api.py` check: in the test collection, write a rating, read the item
  back, confirm `user_data.rating` and that the other `user_data` fields are
  unchanged, then restore the previous state.
