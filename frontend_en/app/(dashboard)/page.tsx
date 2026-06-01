import { DashboardView } from "@/components/DashboardView";
import { getDashboardOverview } from "@/lib/dashboard";
import { parseFilters } from "@/lib/filters";

export const dynamic = "force-dynamic";

export default async function DashboardPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const filters = parseFilters(await searchParams);
  const overview = await getDashboardOverview({ ...filters, page: 1 });

  return <DashboardView overview={overview} filters={filters} />;
}
