const NO_VERIFY_MODES = new Set(["allow", "prefer", "require"]);

function truthy(value) {
  return ["1", "true", "yes", "on"].includes(String(value || "").trim().toLowerCase());
}

export function databasePoolConfig(databaseUrl, env = process.env) {
  if (!databaseUrl) return null;
  let url;
  try {
    url = new URL(databaseUrl);
  } catch {
    return { connectionString: databaseUrl };
  }

  const sslMode = (url.searchParams.get("sslmode") || "").trim().toLowerCase();
  const host = url.hostname.toLowerCase();
  const explicitNoVerify =
    sslMode === "no-verify" ||
    truthy(env.SALF1_DATABASE_SSL_NO_VERIFY) ||
    (truthy(url.searchParams.get("uselibpqcompat")) && sslMode === "require");
  const altareSelfSigned =
    (host === "altare.global" || host.endsWith(".altare.global")) &&
    NO_VERIFY_MODES.has(sslMode);

  if (!explicitNoVerify && !altareSelfSigned) {
    return { connectionString: databaseUrl };
  }

  // node-postgres treats sslmode=require as verify-full. Altare managed
  // Postgres uses a self-signed certificate, so keep TLS encryption but do
  // not verify that certificate. Remove sslmode/uselibpqcompat so they cannot
  // override the explicit ssl object below.
  url.searchParams.delete("sslmode");
  url.searchParams.delete("uselibpqcompat");
  return {
    connectionString: url.toString(),
    ssl: { rejectUnauthorized: false }
  };
}
