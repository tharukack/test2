import { DashboardView } from "@/components/DashboardView";
import { getDashboardOverview } from "@/lib/dashboard";
import { formatFilterDate, parseFilters } from "@/lib/filters";
import { DashboardFilters } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function DashboardPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const parsed = parseFilters(await searchParams);
  const liveFilters: DashboardFilters = {
    ...parsed,
    from: "1970-01-01",
    to: formatFilterDate(new Date()),
    page: 1,
  };
  const overview = await getDashboardOverview(liveFilters);

  return <DashboardView overview={overview} />;
}
