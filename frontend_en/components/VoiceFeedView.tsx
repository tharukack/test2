"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { Copy, Radio } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import { formatDateTime, formatNumber } from "@/lib/format";
import { VoiceFeedEntry, VoiceFeedSummary } from "@/lib/types";
import { buildVoiceFeedCopyText } from "@/lib/voice-feed-format";


type VoiceFeedViewProps = {
  summaries: VoiceFeedSummary[];
  selectedVoiceFeedId: string;
  entries: VoiceFeedEntry[];
};


async function writeClipboardText(text: string) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }

  const textArea = document.createElement("textarea");
  textArea.value = text;
  textArea.readOnly = true;
  textArea.style.position = "fixed";
  textArea.style.left = "-9999px";
  document.body.appendChild(textArea);
  textArea.select();

  const copied = document.execCommand("copy");
  textArea.remove();
  if (!copied) {
    throw new Error("Clipboard copy failed");
  }
}


export function VoiceFeedView({ summaries, selectedVoiceFeedId, entries }: VoiceFeedViewProps) {
  const router = useRouter();
  const [copyStatus, setCopyStatus] = useState("");
  const copyText = useMemo(() => buildVoiceFeedCopyText(entries), [entries]);

  useEffect(() => {
    if (!copyStatus) {
      return;
    }
    const timeoutId = window.setTimeout(() => setCopyStatus(""), 2000);
    return () => window.clearTimeout(timeoutId);
  }, [copyStatus]);

  function selectVoiceFeed(voiceFeedId: string) {
    if (!voiceFeedId) {
      router.push("/voice-feed");
      return;
    }
    router.push(`/voice-feed?voiceFeedId=${encodeURIComponent(voiceFeedId)}`);
  }

  async function copyAll() {
    try {
      await writeClipboardText(copyText);
      setCopyStatus("Copied");
    } catch {
      setCopyStatus("Copy failed");
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Voice Feed</h1>
        <p className="text-sm text-muted-foreground">Inspect one-way voice lines captured by the voice-feed WebSocket.</p>
      </div>

      <Card>
        <CardContent className="flex flex-col gap-3 p-5 md:flex-row md:items-end md:justify-between">
          <div className="w-full space-y-2 md:max-w-xl">
            <label className="text-sm font-medium" htmlFor="voice-feed-id">
              Voice feed ID
            </label>
            <Select
              id="voice-feed-id"
              value={selectedVoiceFeedId}
              onChange={(event) => selectVoiceFeed(event.currentTarget.value)}
            >
              {summaries.length === 0 ? <option value="">No voice feeds</option> : null}
              {summaries.map((summary) => (
                <option key={summary.voiceFeedId} value={summary.voiceFeedId}>
                  {summary.voiceFeedId} ({formatNumber(summary.entryCount)})
                </option>
              ))}
            </Select>
          </div>

          <div className="flex items-center gap-3">
            {copyStatus ? <span className="text-sm text-muted-foreground">{copyStatus}</span> : null}
            <Button type="button" variant="outline" disabled={entries.length === 0} onClick={() => void copyAll()}>
              <Copy className="h-4 w-4" />
              Copy All
            </Button>
          </div>
        </CardContent>
      </Card>

      {selectedVoiceFeedId ? (
        <div className="space-y-4">
          <div className="flex items-center gap-2 text-sm text-muted-foreground">
            <Radio className="h-4 w-4" />
            <span>{formatNumber(entries.length)} logged voice lines, newest first</span>
          </div>

          {entries.map((entry) => (
            <Card key={entry.entryId}>
              <CardHeader className="gap-2 border-b">
                <CardTitle className="flex flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
                  <span className="font-mono text-sm">{entry.requestId}</span>
                  <time className="text-xs font-normal text-muted-foreground">{formatDateTime(entry.receivedAt)}</time>
                </CardTitle>
              </CardHeader>
              <CardContent className="pt-5">
                <p className="whitespace-pre-wrap break-words text-sm leading-6">
                  {entry.transcription || <span className="italic text-muted-foreground">No speech detected</span>}
                </p>
              </CardContent>
            </Card>
          ))}

          {entries.length === 0 ? (
            <Card>
              <CardContent className="p-8 text-center text-sm text-muted-foreground">
                No voice lines have been logged for this feed.
              </CardContent>
            </Card>
          ) : null}
        </div>
      ) : (
        <Card>
          <CardContent className="p-8 text-center text-sm text-muted-foreground">
            No voice-feed data is available.
          </CardContent>
        </Card>
      )}
    </div>
  );
}
