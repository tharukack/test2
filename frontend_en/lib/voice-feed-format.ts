import { VoiceFeedEntry } from "@/lib/types";


export function buildVoiceFeedCopyText(entries: VoiceFeedEntry[]): string {
  return [...entries]
    .sort((left, right) => {
      const timeDifference = Date.parse(left.receivedAt) - Date.parse(right.receivedAt);
      return timeDifference || left.entryId.localeCompare(right.entryId);
    })
    .map((entry) => entry.transcription)
    .join("\n");
}

