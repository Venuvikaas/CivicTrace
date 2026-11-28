/** Validate runtime secrets/settings in standalone images as well as next start. */
export async function register(): Promise<void> {
  if (process.env.NEXT_RUNTIME === "nodejs") {
    const { browserAuthConfig, browserAuthEnabled } = await import("./lib/auth/config");
    const { configuredApiOrigin } = await import("./lib/server-api-proxy");
    configuredApiOrigin();
    if (browserAuthEnabled()) browserAuthConfig();
  }
}
