# Optional AWS Bedrock integration

The optional adapter uses Bedrock Runtime Converse with Amazon Nova Micro in
`us-east-1`. Existing OpenAI configs, commands, structured outputs, and evaluation
behavior remain available. Missing `provider` continues to mean OpenAI. Retrieval,
the dashboard, the showcase, and normal CI do not require boto3 or AWS credentials.

This implementation has mocked offline coverage only. No live Bedrock generation,
AWS resources, credentials, deployment, or model quality comparison has been
performed as part of this change. The budget email is verified according to the
user; this application does not query or modify AWS Budgets.

## Estimated spending guard

`configs/rag_bedrock.json` defaults to a cumulative $1 local estimated budget and
100 attempted requests. Both `ask` and `benchmark` use the same guard. The budget
cannot exceed $1 through validated configuration. This is cumulative, with no
monthly reset. All Bedrock configurations should use the same absolute ledger
path when running from different working directories.

Before SDK client creation or inference, the adapter reserves the entire estimated
request cost in `reports/bedrock/spending.json`. Reservations are never refunded,
even on missing SDK, authentication failures, timeouts, malformed output, or lower
reported usage. Actual token counts appear in generation traces when supplied by
Bedrock; the ledger records conservative reservations, not an AWS bill.

The estimate uses the previously reviewed US East Nova Micro on-demand rates:
$0.035 per million input tokens and $0.14 per million output tokens. It charges
twice the cost of one input token per UTF-8 byte of system prompt and evidence,
plus 2,048 overhead tokens, plus the full configured output token limit. Input is
limited to 16 KiB and output to 512 tokens (default 256). At those maximum limits,
one reservation is $0.0014336; 100 such reservations total $0.14336. Rates must be
reviewed against [AWS pricing](https://aws.amazon.com/bedrock/pricing/) before live
use. Tokenization, pricing changes, taxes, and other AWS services can affect costs.

Only the pinned model and region are accepted. Inference profiles, other models,
custom endpoints, and automatic retries are excluded. An exclusive lock prevents
concurrent reservations; an atomic replacement persists the ledger before the
request. A corrupt, inaccessible, or locked ledger blocks requests. After a crash,
inspect the ledger and confirm no process is running before manually removing a
leftover `.lock`; do not delete the spending ledger to continue testing.

This guard covers only calls through this adapter. Deleting/changing the ledger,
using another checkout/path, using AWS directly, or changing the code bypasses it.
Keep the ledger outside ephemeral deployment storage if this adapter is deployed
later. The verified $1/month AWS budget is an alert, not a guaranteed hard cap.
Keep total testing under the user's $5 limit, including all services and other
requests. No paid tests should run automatically in CI.

## Later local setup (not executed)

1. Review the AWS region, Nova Micro availability, and current prices. Confirm the
   budget alert recipient is active. No Bedrock Knowledge Base, S3 bucket, vector
   database, or model hosting resource is needed: retrieval remains local BM25.
2. In a separately authorized setup step, install the optional dependency with
   `.\.venv\Scripts\python -m pip install -e ".[bedrock]"`. Nothing was installed
   for the offline implementation and tests.
3. Configure a temporary-credential AWS profile named `opsguard` using your chosen
   AWS sign-in method. Never paste credentials into chat, source files, or config.
   The SDK uses its normal credential chain; no OpenAI key is sent to AWS.
   The minimal inference permission is `bedrock:InvokeModel` on
   `arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-micro-v1:0`.
   Administrative permissions are unnecessary for inference. Authentication setup
   may need additional identity-service permissions appropriate to your account.
4. First verify local retrieval, which does not construct an AWS client:

   ```powershell
   .\.venv\Scripts\python -m opsguard_rag retrieve --config configs/rag_bedrock.json --question "Is there a prepayment penalty?"
   ```

5. Only after explicit authorization for paid testing, run one question:

   ```powershell
   .\.venv\Scripts\python -m opsguard_rag ask --config configs/rag_bedrock.json --question "Is there a prepayment penalty?"
   ```

   Review the answer, citation IDs, token usage, ledger reservation, and AWS costs
   before any batch run. `ask` captures an answer; it does not itself grade it.
   A later authorized benchmark automatically evaluates saved answers/citations:

   ```powershell
   .\.venv\Scripts\python -m opsguard_rag benchmark --config configs/rag_bedrock.json --output-dir reports/bedrock/first-benchmark
   ```

Converse requests contain only the question, retrieved evidence, and grounding
instructions. Nova Micro is prompted for JSON and the result is validated locally
against the same answer schema; this is not provider-enforced structured output.
Malformed, refused, or truncated output fails without a repair call. Citations
are preserved unchanged so the evaluator can expose invalid IDs. Saved benchmark
manifests include provider configuration and traces include reported token usage.

## Deployment remains unfinished

The existing dashboard is a local read-only HTTP server. This change does not
provide cloud infrastructure, public authentication, TLS, hosting, durable cloud
ledger storage, or a deployment pipeline. A low-cost portfolio next step is to
prepare a static export of sanitized saved reports for private S3/CloudFront
hosting; that export and infrastructure still need implementation and review.
Keep generation local initially to avoid a public billable endpoint. Do not expose
the local dashboard directly to the internet. Choose hosting and estimate its
separate costs before creating resources; Bedrock charges do not include hosting.
