# Trust & Provenance Integration

**Canonical policy:** [MR_SIAVASH TRUST & PROVENANCE](https://github.com/MRSIAVASSHIRBOT/MR_SIAVASH_HUB_AI/tree/main/docs/trust-provenance)  
**Product:** `MR_SIAVASH_EL_AI`  
**Product responsibility:** Personal conversational agent and Telegram interface  
**Status:** Integrated by reference; product-specific artifact attestation and legal review remain open.

## Product boundary

This repository remains the authoritative source for its own source tree, dependencies, build outputs, data and release process. The HUB trust-provenance program coordinates shared identity conventions, evidence schemas, signing tools, and portfolio-wide audit policy. It does not transfer this product's authorship, ownership, operational responsibility or legal obligations to HUB.

## Minimum repository controls

- `CITATION.cff` records the declared citation identity for this software repository.
- `.github/CODEOWNERS` routes review requests to the repository owner. It does not enforce approval without repository branch-protection/ruleset configuration.
- Git history and commit verification must be preserved and reviewed against exact commit SHAs.
- Third-party dependencies, fonts, images, media, models, datasets and external content require a separate inventory and license review.
- Release artifacts must be tied to their exact source commit and digest and receive a verifiable SBOM/build attestation before being described as provenance-complete.
- Do not treat public repository visibility, citation metadata, commit author fields or a cryptographic signature as independent proof of legal copyright ownership.

## Outstanding acceptance

This documentation change does not create a signed release, attest a production deployment, approve any license, clear a trademark, or change repository settings. The product maintainer must add a product-specific build-and-attestation workflow for the actual distributable output (including platform signing where applicable), run it on a reviewed release candidate, and archive exact-source/artifact evidence.

For cross-product phase status, legal gates and key custody, use the canonical HUB audit and registries linked above.
