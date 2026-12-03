# Claude Haiku 5.5 evidence calibration attempt

**Status:** Blocked. All eight attempts returned HTTP 403, including Bedrock
and Vertex retests after separate account allowlist changes. None returned a
completion or usage record; no Haiku score is available.

## Matched design

The non-batch model `anthropic/claude-haiku-5.5` was scheduled on the same twelve
synthetic prompts, `high` and `max` effort settings, 8,192-token output cap, and
evaluation criteria as the [DeepSeek calibration](deepseek-evidence-calibration.md).
The original schedule pins the first-party Anthropic route with fallbacks disabled. No conversation
history, tools, answer key, or OPERA material is included. Effort values are
vendor-specific, so even a complete run would compare configurations, not
equal reasoning budgets.

## Token and price estimates

The [OpenRouter catalog](https://openrouter.ai/anthropic/claude-haiku-5.5) lists
$0.10 per million input and $0.50 per million output tokens below 100,000 input
tokens per request. At 100,000 or more, the catalog lists $0.50 and $2.50 per
million, respectively. Total tokens across separate requests do not determine
the tier. Reasoning tokens count toward output, even when reasoning text is
omitted from the response.

The prior DeepSeek capture reported 5,625 input and 27,809 output tokens, of
which 26,017 were reasoning tokens. At Haiku's short-input rates, that exact
observed usage would cost about $0.0145. This is a reference calculation, not
a forecast of Haiku's tokenizer or reasoning usage. Across the twelve planned
requests the longest pair of messages is 2,729 UTF-8 bytes before framing.
Using a 4,096-input-token reserve and the 8,192-output-token cap per request at
short-input rates gives $0.0540672 of model fees, within the approved $0.06
budget. The input reserve is not a provider-enforced token limit; the runner
checks reported usage against it and the tier threshold after a successful call.

## Observed outcome and verification

The first submission returned HTTP 403 after about 1.6 seconds. The runner
retained the status but not the error body, so the cause is undetermined. A
separate read-only key check succeeded and indicated sufficient key allowance;
it did not establish endpoint access. The remaining eleven requests were not sent.

A separately authorized probe used the configured local HTTP proxy. The public
model catalog was reachable, but a single completion request with a byte-identical
body and the same pinned Anthropic route returned HTTP 403 after about 0.9 seconds.
The API message was: "The request is prohibited due to a violation of provider
Terms Of Service." The response does not specify which rule applied.

A second authorized probe used the alternate local proxy on port 1080. The
public catalog was again reachable, but the same completion body returned HTTP
403 with API error code 403 after about 0.5 seconds. The capture does not establish
whether the reason was the same.

A third authorized probe used the local proxy on port 2080. The public catalog
was reachable, but the same completion body returned HTTP 403 after about one
second, with the same provider terms message as the first proxy probe. The
response included no usage record. The first four attempts all pinned the
first-party Anthropic route.

After the owner enabled Anthropic-group ZDR, the first-party route was no
longer eligible under that setting. The OpenRouter ZDR catalog listed both
Amazon Bedrock and Google Vertex for this model at the same prices. Each was
probed once through port 4080, with the original synthetic messages, explicit
ZDR, and no fallbacks. Bedrock and Vertex both returned HTTP and API code 403
with an error referring to provider terms. Neither returned usage. The exact
rule or access condition was not established. No capture establishes an actual
charge, and H01 is unchanged.

After the owner added Amazon Bedrock to the account provider allowlist, the
API-key eligibility preview marked it as allowed. At 2026-12-01 15:09:39 UTC,
one retest through port 4080 used a byte-identical copy of the earlier Bedrock
request, including explicit ZDR, the original price limits, and no fallbacks.
It still returned HTTP and API code 403 with a provider-terms error and no
usage. The dashboard change did not resolve the observed rejection. The
capture does not identify whether the decision was made by OpenRouter or by
an upstream provider.

The owner's November 17 workspace generation logs showed successful Haiku 5.5
calls through Google Vertex. The displayed logs did not identify a local proxy
port or show a key filter. After the owner added Google Vertex to the account
allowlist, a single retest at 2026-12-01 15:21:18 UTC through port 4080 used a
byte-identical copy of the earlier Vertex request, still with explicit ZDR,
the original price limits, and no fallbacks. It returned HTTP and API code
403 with a provider-terms error, no usage, and no request ID in the checked
response headers. The evidence does not establish which rule rejected it.
No further inference was attempted.

From the local-only `references/model-evidence-calibration-haiku/` directory,
verify the preflight and the failed captures without making any model requests:

```bash
set -euo pipefail
sha256sum --strict -c inputs.sha256
sha256sum --strict -c live-v1/results.sha256
sha256sum --strict -c proxy-probe-v1/results.sha256
sha256sum --strict -c proxy-probe-v2/results.sha256
sha256sum --strict -c proxy-probe-v3/results.sha256
sha256sum --strict -c privacy-route-probe-v1/results.sha256
sha256sum --strict -c privacy-route-probe-v2/results.sha256
sha256sum --strict -c bedrock-allowlist-probe-v1/results.sha256
sha256sum --strict -c vertex-allowlist-probe-v1/results.sha256
python3 -B run_haiku.py plan . | cmp live-v1/requests.json -
test "$(sha256sum proxy-probe-v1/body.json | cut -d ' ' -f 1)" = \
  "$(jq -er .body_sha256 live-v1/attempt-01.json)"
cmp proxy-probe-v1/body.json proxy-probe-v2/body.json
cmp proxy-probe-v1/body.json proxy-probe-v3/body.json
for probe in privacy-route-probe-v{1,2}; do
  cmp <(jq -Sc 'del(.provider.only,.provider.zdr)' proxy-probe-v1/body.json) \
      <(jq -Sc 'del(.provider.only,.provider.zdr)' "$probe/body.json")
done
cmp privacy-route-probe-v1/body.json bedrock-allowlist-probe-v1/body.json
cmp privacy-route-probe-v2/body.json vertex-allowlist-probe-v1/body.json
```
