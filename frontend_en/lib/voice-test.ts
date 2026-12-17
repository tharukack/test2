import { createHmac, randomUUID } from "node:crypto";

const signingPrefix = "bugsy-dashboard-test.v1.";

export function voiceTestConfig() {
  const secret = process.env.AUTH_TEST_BYPASS_TOKEN?.trim();
  const target = process.env.BUGSY_VOICE_TEST_WS_URL?.trim();
  if (!secret || secret.length < 32 || !target) return null;

  try {
    const url = new URL(target);
    const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
    if (url.username || url.password || url.hash || url.search || (url.protocol !== "wss:" && !(url.protocol === "ws:" && loopback))) {
      return null;
    }
    return { secret, websocketUrl: url.href };
  } catch {
    return null;
  }
}

export function createVoiceTestTicket(origin: string, secret: string) {
  const payload = Buffer.from(JSON.stringify({
    origin,
    nonce: randomUUID(),
    exp: Math.floor(Date.now() / 1000) + 45,
  })).toString("base64url");
  const signature = createHmac("sha256", secret).update(signingPrefix + payload).digest("hex");
  return payload + "." + signature;
}
