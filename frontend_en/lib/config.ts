const env = process.env;

function requireEnv(name: string): string {
  const value = env[name];
  if (!value) {
    throw new Error(`Missing required environment variable: ${name}`);
  }
  return value;
}

export function getDatabaseUrl(): string {
  const direct = env.DATABASE_URL;
  if (direct) {
    return direct;
  }

  const dbName = env.DB_NAME;
  const dbUser = env.DB_USER;
  const dbPassword = env.DB_PASSWORD;
  const dbHost = env.DB_HOST;
  const dbPort = env.DB_PORT ?? "5432";

  if (!dbName || !dbUser || !dbPassword || !dbHost) {
    throw new Error("Missing DATABASE_URL and incomplete DB_* environment variables");
  }

  return `postgresql://${encodeURIComponent(dbUser)}:${encodeURIComponent(dbPassword)}@${dbHost}:${dbPort}/${dbName}`;
}

export function shouldUseDbSsl(): boolean {
  return (env.DB_SSL ?? "false").toLowerCase() === "true";
}

export function shouldUseSessionCookieSecure(): boolean {
  const configured = env.SESSION_COOKIE_SECURE;
  if (configured) {
    return configured.toLowerCase() === "true";
  }

  return env.NODE_ENV === "production";
}

export function getAdminCredentials() {
  return {
    username: requireEnv("ADMIN_USERNAME"),
    password: requireEnv("ADMIN_PASSWORD"),
  };
}

export function getSessionSecret(): string {
  return requireEnv("SESSION_SECRET");
}
