import { Pool } from "pg";

import { getDatabaseUrl, shouldUseDbSsl } from "@/lib/config";

declare global {
  // eslint-disable-next-line no-var
  var __bugsyDashboardPool__: Pool | undefined;
}

function createPool() {
  return new Pool({
    connectionString: getDatabaseUrl(),
    ssl: shouldUseDbSsl() ? { rejectUnauthorized: false } : false,
  });
}

export function getDb(): Pool {
  if (global.__bugsyDashboardPool__) {
    return global.__bugsyDashboardPool__;
  }

  const pool = createPool();

  if (process.env.NODE_ENV !== "production") {
    global.__bugsyDashboardPool__ = pool;
  }

  return pool;
}
