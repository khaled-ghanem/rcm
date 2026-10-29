# Hosting in the Kingdom: options and monthly cost (estimate, 2026-10-27)

Research and arithmetic only: nothing was created or changed in any cloud account. Prices move and some figures below
come from third-party price lists; confirm each one in the provider's console or price list before a quote or a
contract. Amounts are US dollars per month (730 hours); SAR = USD x 3.75.

## Why this exists

Real patient data needs its own place and a compliance review with the hospital (the owner's standing rule). The dev
and demo servers are AWS instances outside the Kingdom; they hold synthetic data only.

## What the rules say (as far as public sources show)

- No health-specific in-Kingdom hosting mandate was found in public sources. The NCA's Cloud Cybersecurity Controls
  (CCC-2:2024) reportedly dropped their in-Kingdom hosting clauses; data localisation moved to the National Data
  Management Office (SDAIA). The PDPL allows transfers abroad under conditions, and a draft would tighten them for
  sensitive data. Most sources are vendor articles: read the PDPL transfer regulation, CCC-2:2024 and the Ministry of
  Health and CHI requirements themselves, and let the hospital's own policy decide. In practice hospitals ask for
  in-Kingdom hosting, so the pilot plans for it.
- The LLM features send text to a model. In the Kingdom that means a model we run there (the local Qwen), since no
  hosted model API with in-Kingdom processing was confirmed.

## Which clouds are in the Kingdom today

| Provider | Region | Status on 2026-10-27 |
|---|---|---|
| Oracle Cloud | Jeddah (me-jeddah-1), Riyadh | live |
| Google Cloud | Dammam (me-central2) | live |
| Microsoft Azure | Saudi Arabia East (Eastern Province, 3 zones) | announced for November 2026 |
| AWS | Saudi Arabia | announced for December 2026; a new region starts with a core set of services |

GPUs: no rentable GPU instance in a Saudi region could be confirmed (one unsourced blog claims otherwise). Plan the
pilot on CPU and check the GPU-by-region pages before promising faster AI features.

## What Teriaq needs (sizing from what was measured)

| Part | Pilot (one hospital) | Notes |
|---|---|---|
| API + worker + web | 8 vCPU, 32 GB | the API peaks ~3 GB measuring rules on a 1.8M-line history; each hospital's own model set ~620 MB in memory |
| Local LLM (Qwen2.5-7B Q4) | 16 vCPU, 32 GB | measured 2.2 tokens/s on 2 vCPU (a text dictation ~80 s); 16 vCPU is an estimate, not a measurement; a 3B model would be about twice as fast |
| PostgreSQL | 2 vCPU, 16 GB, self-managed | or the provider's managed PostgreSQL (more per month, less work) |
| Disk + object storage | 200 GB + 100 GB | models ~5 GB, batches, the encrypted claims text |

## Monthly cost

### Oracle Cloud, Jeddah (live; the cheapest found)

OCI prices E5 Flex instances per OCPU (= 2 vCPU) at $0.03/hour and per GB of memory at $0.002/hour, the same in Jeddah as
elsewhere (Oracle's E5 announcement; Cloud-Mercato lists the same $0.248/hour for 4 OCPU + 64 GB in me-jeddah-1).

| Part | Shape | $/month |
|---|---|---|
| API + worker + web | E5 Flex 4 OCPU, 32 GB: 4 x 0.03 + 32 x 0.002 = $0.184/h | 134 |
| Local LLM | E5 Flex 8 OCPU, 32 GB: $0.304/h | 222 |
| PostgreSQL | E5 Flex 2 OCPU, 16 GB: $0.092/h | 67 |
| Storage | 300 GB block + object, about $0.03/GB (to confirm) | ~10 |
| **Total** | with the local LLM / without it | **~433 (~SAR 1,620) / ~211 (~SAR 790)** |

Outbound traffic: OCI's first 10 TB a month are free (to confirm for these regions).

### Google Cloud, Dammam (live)

Third-party price lists put Dammam about 60% above us-central1: e2-standard-2 (2 vCPU, 8 GB) ~$78/month on demand
($49 with a 1-year commitment, $35 with 3 years); e2-standard-8 (8 vCPU, 32 GB) ~$313/month.

| Part | Shape | $/month (on demand) |
|---|---|---|
| API + worker + web | e2-standard-8 | ~313 |
| Local LLM | e2-standard-16 (scaled from e2-standard-8) | ~626 |
| PostgreSQL | e2-standard-2, self-managed | ~78 |
| Storage | 300 GB | ~30 (to confirm) |
| **Total** | with the local LLM / without it | **~1,050 (~SAR 3,940) / ~420 (~SAR 1,580)** |

A 1-year commitment takes roughly 35-40% off the instances.

### AWS and Azure in the Kingdom (not live yet)

Not priceable before they open (Azure November 2026, AWS December 2026). The stack is built on AWS today (EC2, S3 with
KMS, IAM roles, SES), so the AWS region is the shortest move: the same docker compose, `scripts/aws_sync.py` and the
bucket layout. Price it the month it opens and compare with the Oracle figures above.

## Recommendation

1. For a pilot with real data before December 2026: Oracle Jeddah, about $430 a month with the local LLM (about $210
   without it), self-managed PostgreSQL, CPU only.
2. When the AWS Saudi region opens: re-price; move there if the difference is small, because the code already uses
   AWS services.
3. Keep the local model on CPU for the pilot and measure it there before promising dictation times; switch to a 3B
   model if the 7B is too slow.

## Sources

- AWS Saudi region, December 2026: https://www.aboutamazon.com/news/aws/aws-cloud-region-saudi-arabia ,
  https://aws.amazon.com/blogs/migration-and-modernization/how-to-plan-your-migration-to-the-aws-region-in-saudi-arabia/
- Azure Saudi Arabia East, November 2026: https://technologymagazine.com/news/how-microsofts-new-saudi-cloud-region-powers-ai-growth ,
  https://www.crnasia.com/news/2026/data-center/microsoft-sets-2026-launch-window-for-saudi-data-center-regi
- Regions live and announced: https://vision2030.ai/sectors/technology/saudi-arabia-cloud-regions/ ,
  https://alskyline.com/kb/cloud-regions-saudi-arabia-2026-guide
- OCI E5 prices: https://blogs.oracle.com/cloud-infrastructure/e5-standard-instance-4th-gen-amd-epyc-processors ,
  https://pcr.cloud-mercato.com/providers/oracle/flavors/vm.standard.e5.flex.4-64
- Google Cloud Dammam prices: https://cloud.google.com/products/compute/pricing/general-purpose ,
  https://gcloud-compute.com/e2-standard-2.html , https://gcloud-compute.com/e2-standard-8.html
- Rules (vendor articles, to check against the official texts): https://azizme.com/en/ksa-hosting-compliance ,
  https://oai.sa/blog/data-residency-in-saudi-arabia
- GPUs in the region (unconfirmed): https://www.spheron.network/blog/gpu-cloud-middle-east-2026/
