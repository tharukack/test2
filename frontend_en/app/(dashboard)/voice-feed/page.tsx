import { VoiceFeedView } from "@/components/VoiceFeedView";
import { getVoiceFeedEntries, getVoiceFeedSummaries } from "@/lib/voice-feed";


export const dynamic = "force-dynamic";


export default async function VoiceFeedPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const selectedParam = Array.isArray(params.voiceFeedId) ? params.voiceFeedId[0] : params.voiceFeedId;
  const summaries = await getVoiceFeedSummaries();
  const selectedVoiceFeedId = selectedParam || summaries[0]?.voiceFeedId || "";
  const entries = await getVoiceFeedEntries(selectedVoiceFeedId);

  return (
    <VoiceFeedView
      summaries={summaries}
      selectedVoiceFeedId={selectedVoiceFeedId}
      entries={entries}
    />
  );
}

