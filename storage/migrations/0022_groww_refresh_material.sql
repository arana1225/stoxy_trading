-- Groww (P-broker-3) — TOTP auto-refresh support.
--
-- Groww's API is NOT a browser OAuth-redirect broker (unlike Zerodha/Upstox).
-- The daily access token (expires ~6 AM IST) is generated server-side from the
-- user's API key + TOTP seed. To auto-refresh without a daily reconnect we must
-- persist that refresh material, encrypted with the same envelope scheme as the
-- access token (nonce||ciphertext under a per-row DEK). Nullable — only Groww
-- rows populate it; Zerodha/Upstox leave it NULL and keep their reconnect flow.
--
-- Stores an AES-GCM ciphertext of a JSON blob: {"api_key": "...", "totp_seed": "..."}.

ALTER TABLE user_broker_accounts ADD COLUMN refresh_material_enc BLOB;
