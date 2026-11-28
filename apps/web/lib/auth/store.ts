import { createCipheriv, createDecipheriv, createHash, randomBytes } from "node:crypto";
import { createClient } from "redis";
import type { BrowserAuthConfig } from "./config";

export interface AtomicStore {
  put(key: string, value: string, ttlSeconds: number): Promise<void>;
  get(key: string): Promise<string | null>;
  take(key: string): Promise<string | null>;
  delete(key: string): Promise<void>;
}

/** Redis is a required shared store. There is deliberately no process-memory fallback. */
export async function connectRedis(config: BrowserAuthConfig): Promise<AtomicStore> {
  const client = createClient({ url: config.redisUrl, disableOfflineQueue: true,
    socket: { connectTimeout: 3000, reconnectStrategy: false } });
  client.on("error", () => { /* Request paths return a sanitized unavailable response. */ });
  let connecting: Promise<void> | undefined;
  async function ready(): Promise<void> {
    if (client.isReady) return;
    if (!connecting) connecting = client.connect().then(() => undefined)
      .catch(error => { client.destroy(); throw error; }).finally(() => { connecting = undefined; });
    await connecting;
  }
  await ready();
  return {
    async put(key, value, ttlSeconds) { await ready(); await client.set(key, value, { EX: ttlSeconds }); },
    async get(key) { await ready(); return client.get(key); },
    async take(key) { await ready(); return client.getDel(key); },
    async delete(key) { await ready(); await client.del(key); },
  };
}

export class AuthStore {
  private readonly prefix: string;
  constructor(private readonly raw: AtomicStore, private readonly config: BrowserAuthConfig) {
    this.prefix = "ct:bff:" + createHash("sha256").update(JSON.stringify([
      config.origin, config.issuer, config.clientId, config.apiAudience,
    ])).digest("hex") + ":";
  }
  private key(kind: "login" | "session", identity: string): string {
    return this.prefix + kind + ":" + createHash("sha256").update(identity).digest("hex");
  }
  async put(kind: "login" | "session", identity: string, value: object, ttl: number): Promise<void> {
    if (!Number.isSafeInteger(ttl) || ttl < 1 || ttl > 900) throw new Error("Invalid session lifetime.");
    const key = this.key(kind, identity);
    const iv = randomBytes(12);
    const cipher = createCipheriv("aes-256-gcm", this.config.encryptionKey, iv, { authTagLength: 16 });
    cipher.setAAD(Buffer.from(key));
    const clear = Buffer.from(JSON.stringify(value));
    if (clear.length > 65536) throw new Error("Session record exceeds its bound.");
    const encrypted = Buffer.concat([cipher.update(clear), cipher.final()]);
    await this.raw.put(key, [iv, cipher.getAuthTag(), encrypted].map(b => b.toString("base64url")).join("."), ttl);
  }
  async get<T>(kind: "login" | "session", identity: string, consume = false): Promise<T | null> {
    const key = this.key(kind, identity);
    const value = await (consume ? this.raw.take(key) : this.raw.get(key));
    if (value === null) return null;
    try {
      if (value.length > 100000) throw new Error("Invalid session record.");
      const [iv, tag, encrypted, extra] = value.split(".");
      if (!iv || !tag || !encrypted || extra) throw new Error("Invalid session record.");
      const ivBytes = Buffer.from(iv, "base64url");
      const tagBytes = Buffer.from(tag, "base64url");
      if (ivBytes.length !== 12 || tagBytes.length !== 16) throw new Error("Invalid session record.");
      const decipher = createDecipheriv("aes-256-gcm", this.config.encryptionKey, ivBytes, { authTagLength: 16 });
      decipher.setAAD(Buffer.from(key));
      decipher.setAuthTag(tagBytes);
      return JSON.parse(Buffer.concat([decipher.update(Buffer.from(encrypted, "base64url")), decipher.final()]).toString("utf8")) as T;
    } catch {
      await this.raw.delete(key);
      return null;
    }
  }
  async delete(kind: "login" | "session", identity: string): Promise<void> {
    await this.raw.delete(this.key(kind, identity));
  }
}
