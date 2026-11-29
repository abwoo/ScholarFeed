/**
 * Cloudflare Email Worker entrypoint (JavaScript -- Cloudflare Email
 * Workers cannot run Python).
 *
 * What it does: receives inbound email at the Cloudflare-managed domain,
 * reads the raw MIME, and POSTs it to the Python Mail-to-Feed service
 * (worker.py: handle_inbound_email) for parsing. The service returns the
 * structured PaperDraft JSON; this worker forwards that JSON to the
 * Backend ingest endpoint.
 *
 * REQUIRED (set as Worker secrets / vars -- see README.md):
 *   FEED_ENGINE_URL  -- e.g. https://feed-engine.example.com/inbound
 *   BACKEND_INGEST_URL -- e.g. https://backend.example.com/api/v1/ingest/email
 *   INGEST_TOKEN     -- shared secret for the Backend ingest endpoint
 *
 * Deploy: `npx wrangler deploy` with an Email Routing rule pointing at
 * this worker. Blocked until the user provides the domain + addresses.
 */
export default {
  async email(message, env, ctx) {
    const raw = await new Response(message.raw).arrayBuffer();
    const engineRes = await fetch(env.FEED_ENGINE_URL, {
      method: "POST",
      headers: { "Content-Type": "message/rfc822" },
      body: raw,
    });
    if (!engineRes.ok) {
      // Do not silently drop mail: forward the raw message to a fallback
      // address so a human can inspect it.
      if (env.FALLBACK_ADDRESS) {
        await message.forward(env.FALLBACK_ADDRESS);
      }
      return;
    }
    const result = await engineRes.json();
    const ingestRes = await fetch(env.BACKEND_INGEST_URL, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Authorization": `Bearer ${env.INGEST_TOKEN}`,
      },
      body: JSON.stringify(result),
    });
    if (!ingestRes.ok && env.FALLBACK_ADDRESS) {
      await message.forward(env.FALLBACK_ADDRESS);
    }
  },
};
