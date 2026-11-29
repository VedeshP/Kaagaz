"""Document vision: photo -> structured fields (extract) and deterministic comparison (compare).

The agent LLM never sees image bytes. Uploads get an `image_id`; `extract_document` reads the
image with a vision model under a JSON schema, masks IDs and caches by sha256; the rules engine
decides mismatches and the LLM only explains them.
"""
