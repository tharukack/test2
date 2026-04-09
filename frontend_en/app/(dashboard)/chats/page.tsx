import { ChatsView } from "@/components/ChatsView";
import { getChatsFilterOptions, getConversationDetail, getConversations } from "@/lib/dashboard";
import { parseFilters } from "@/lib/filters";

export const dynamic = "force-dynamic";

export default async function ChatsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const filters = parseFilters(params);
  const selectedSessionParam = Array.isArray(params.selectedSessionId) ? params.selectedSessionId[0] : params.selectedSessionId;

  const [result, options] = await Promise.all([getConversations(filters), getChatsFilterOptions(filters)]);

  const selectedSessionId = selectedSessionParam || result.items[0]?.sessionId || "";
  const detail = selectedSessionId ? await getConversationDetail(selectedSessionId) : null;

  return (
    <ChatsView
      filters={filters}
      options={options}
      result={result}
      selectedSessionId={selectedSessionId}
      detail={detail}
    />
  );
}
