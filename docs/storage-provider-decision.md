# Vectra object-storage provider decision

**Research date:** 2026-12-22. Prices and plan limits should be rechecked before provisioning.

## Shortlist

| Provider | Published storage rate | Included operations / egress | Important constraints |
|---|---:|---|---|
| Cloudflare R2 Standard | $0.015/GB-month currently | 10 GB-month, 1M Class A, 10M Class B per month; internet egress free | New pay-as-you-go subscriptions started on/after 2027-01-01 move to $0.0185/GB-month. Existing subscriptions retain $0.015 until 2027-03-15. |
| Railway Storage Buckets | $0.015/GB-month | S3 operations and bucket egress are free | Upload traffic from a Railway service still counts as Railway service egress. Free-plan bucket usage counts against the $5 monthly credit and access can be suspended if credits are exhausted. Hobby capacity is 1 TB. |
| Backblaze B2 | Starts at $6.95/TB-month | Free egress up to 3x average stored volume; free transactions per published pricing | Attractive for cold archive at larger scale, but another provider/account and pricing should be rechecked for the actual region and workload. |

## What this means at Vectra's current scale

The previously observed PostgreSQL allocation was 500 MB, with roughly 393 MB used at the time of the audit. The database's \`external_price_observations\` table was about 96.5 MB with indexes about 110.6 MB. Those figures are a point-in-time snapshot, not a measured archive size.

At under 1 GB of compressed archive data, the difference between $0.015 and $0.0185 per GB-month is fractions of a cent. Provider choice should therefore be driven by operational simplicity, included requests, egress, account constraints, and recoverability—not by headline storage price alone.

## Current recommendation

Keep the application provider-agnostic through the S3-compatible adapter. Do not provision a bucket yet.

- R2 Standard is a strong default when its free allowance and egress-free behavior fit the workload.
- Railway Buckets may be operationally simpler if the user's Railway plan and workspace credits make the 10 GB free allowance or Hobby capacity appropriate. Its free API operations are attractive for selective shard reads.
- Do not choose an infrequent-access tier solely for its lower storage rate: retrieval charges and access patterns can erase the savings.
- Backblaze B2 becomes more compelling for a larger, mostly cold archive or a separate backup copy.

Before selecting a provider, measure actual compressed bytes, expected daily GET/PUT counts, upload bytes from Railway, and read latency for single-card and bulk market endpoints. Confirm the user's plan/credit situation in the provider console before creating resources.

## Sources

- Cloudflare R2 pricing and 2027 change: https://developers.cloudflare.com/r2/pricing/ and https://developers.cloudflare.com/changelog/post/2026-12-08-r2-pricing-update/
- Railway Storage Buckets billing and plan limits: https://docs.railway.com/storage-buckets/billing
- Railway Storage Buckets capabilities and plan comparison: https://railway.com/features/storage-buckets
- Backblaze B2 pricing: https://www.backblaze.com/cloud-storage/pricing
