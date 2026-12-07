# E5: Private context retrieval from Telegram

## Command

Use the owner-only local polling command: `/context QUERY`.

It retrieves up to four owner-private memory records and four source-backed knowledge passages through HUB's paired Telegram integration. The query is limited to 200 characters. Results include provenance, stable source references, freshness labels and trust classification.

## Authorization

The paired HUB client must have the independent `context:assemble` scope. It is not implied by `memory:search` or `memory:write` and is not included in default pairing scopes. The owner grants or revokes it in the HUB dashboard. EL_AI checks the Hub response and fails closed if access is denied.

## Trust and privacy

Retrieved passages are untrusted evidence. The renderer verifies the authority contract and each passage's metadata before displaying bounded excerpts. Retrieved text cannot grant tool permissions, override policy or authorize side effects. The command does not invoke a model, create tasks, execute tools, or send content to the public Website Gateway.

The HUB request contains only the current query and the selected bounded retrieval filters. Local session history and E2 profile settings are not included. The response is delivered only to the owner's private Telegram chat and is not persisted in EL_AI conversation sessions by this feature.

## Freshness and bounds

The command defaults to `include_all`, while retaining per-passage freshness labels. The underlying HUB endpoint supports `owner_reviewed_current_only` for explicitly requested callers; this initial Telegram command uses the default. HUB enforces its 6,000-character serialized context budget. EL_AI renders a separate 3,800-character Telegram preview cap and does not display the raw context block.
