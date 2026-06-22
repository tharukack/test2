import { BillingView } from "@/components/BillingView";
import { getDashboardOverview } from "@/lib/dashboard";
import { parseFilters } from "@/lib/filters";

export const dynamic = "force-dynamic";

export default async function BillingPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const filters = parseFilters(await searchParams);
  const overview = await getDashboardOverview({ ...filters, page: 1 });

  return <BillingView overview={overview} filters={filters} />;
}
