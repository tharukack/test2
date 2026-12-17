"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { AlertCircle, ChevronDown, Copy, Download } from "lucide-react";

import { SourceBadge } from "@/components/SourceBadge";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Select } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { formatDateTime, formatDuration, formatNumber, formatPercent } from "@/lib/format";
import { toSearchParams } from "@/lib/filters";
import { ChatsFilterOptions, DashboardFilters, SessionDetail, SessionListItem, SessionListResult } from "@/lib/types";
import { cn } from "@/lib/utils";

type ChatsViewProps = {
  filters: DashboardFilters;
  options: ChatsFilterOptions;
  result: SessionListResult;
  selectedSessionId: string;
  details: SessionDetail[];
};

function formatSessionStamp(value: string) {
  return new Intl.DateTimeFormat("en-AU", {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(new Date(value));
}

function withSelection(filters: DashboardFilters, page: number, selectedSessionId: string) {
  const base = toSearchParams({ ...filters, page });
  const params = new URLSearchParams(base);
  if (selectedSessionId) {
    params.set("selectedSessionId", selectedSessionId);
  }
  return params.toString();
}

function getManualEndButtonTitle(session: SessionListItem) {
  if (session.canEndManually) {
    return "End session";
  }
  if (session.endedAt) {
    return "Session already ended";
  }
  return "Available 48 hours after session start";
}

type TranscriptEntry = {
  key: string;
  role: string;
  text: string;
  createdAt: string;
  source?: string | null;
};

function getTranscriptRoleOrder(role: string) {
  if (role === "user") {
    return 0;
  }
  if (role === "assistant") {
    return 1;
  }
  return 2;
}

function compareTranscriptEntries(a: TranscriptEntry, b: TranscriptEntry) {
  const aTime = Date.parse(a.createdAt);
  const bTime = Date.parse(b.createdAt);
  if (Number.isFinite(aTime) && Number.isFinite(bTime) && aTime !== bTime) {
    return aTime - bTime;
  }

  return getTranscriptRoleOrder(a.role) - getTranscriptRoleOrder(b.role);
}

function getTurnResponse(turn: SessionDetail["turns"][number]) {
  return turn.finalResponseText || turn.smallTalkResponse || turn.calmingResponse || "";
}

function buildTranscriptEntries(detail: SessionDetail): TranscriptEntry[] {
  if (detail.messages.length > 0) {
    return detail.messages
      .map((message) => ({
        key: message.messageId,
        role: message.role,
        text: message.text,
        createdAt: message.createdAt,
      }))
      .sort(compareTranscriptEntries);
  }

  return detail.turns.flatMap((turn) => {
    const entries: TranscriptEntry[] = [
      {
        key: `${turn.turnId}-query`,
        role: "user",
        text: turn.rawQuery,
        createdAt: turn.createdAt,
      },
    ];
    const response = getTurnResponse(turn);
    if (response) {
      entries.push({
        key: `${turn.turnId}-response`,
        role: "assistant",
        text: response,
        createdAt: turn.completedAt || turn.updatedAt || turn.createdAt,
        source: turn.responseSource,
      });
    }
    return entries;
  });
}

function cleanFilenamePart(value: string) {
  return value.trim().replace(/[^a-zA-Z0-9._-]+/g, "-").replace(/^-+|-+$/g, "");
}

function buildTranscriptExportText(details: SessionDetail[]) {
  const lines: string[] = [
    "Bugsy Chat Export",
    `Generated: ${formatDateTime(new Date().toISOString())}`,
    `Loaded sessions: ${details.length}`,
    "",
  ];

  for (const detail of details) {
    const session = detail.session;
    const transcriptEntries = buildTranscriptEntries(detail);

    lines.push(`Session ${session.sessionId}`);
    lines.push(`User: ${session.userDisplayName} (${session.patientId})`);
    lines.push(`Device: ${session.deviceId || "-"}`);
    lines.push(`Status: ${session.status}`);
    lines.push(`Started: ${formatDateTime(session.startedAt)}`);
    lines.push(`Ended: ${formatDateTime(session.endedAt)}`);
    lines.push(`Duration: ${formatDuration(session.durationSeconds)}`);
    lines.push(`Turns: ${session.turnCount}`);
    lines.push("");

    if (transcriptEntries.length === 0) {
      lines.push("No messages or completed turn responses are available for this session.");
    } else {
      for (const entry of transcriptEntries) {
        const source = entry.source ? ` [${entry.source}]` : "";
        lines.push(`[${formatDateTime(entry.createdAt)}] ${entry.role}${source}`);
        lines.push(entry.text);
        lines.push("");
      }
    }

    lines.push("-".repeat(72));
    lines.push("");
  }

  return lines.join("\n").trimEnd() + "\n";
}

function buildSimpleTranscriptExportText(details: SessionDetail[]) {
  const lines: string[] = [];

  for (const detail of details) {
    for (const entry of buildTranscriptEntries(detail)) {
      lines.push(`${entry.role}: ${entry.text}`);
      lines.push("");
    }
  }

  return lines.join("\n").trimEnd() + "\n";
}

function buildTranscriptFilename(details: SessionDetail[]) {
  if (details.length === 1) {
    const session = details[0].session;
    return `bugsy-chat-${cleanFilenamePart(session.sessionId.slice(0, 8))}.txt`;
  }

  const firstDay = details[0]?.session.startedAt.slice(0, 10);
  const lastDay = details[details.length - 1]?.session.startedAt.slice(0, 10);
  const range = firstDay && lastDay ? `${firstDay}-to-${lastDay}` : "loaded";
  return `bugsy-chats-${cleanFilenamePart(range)}.txt`;
}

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

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="space-y-2">
      <Label>{label}</Label>
      {children}
    </div>
  );
}

function Score({ label, value }: { label: string; value: number }) {
  return (
    <div>
      <div className="mb-1 flex justify-between text-sm">
        <span>{label}</span>
        <span className="text-muted-foreground">{formatPercent(value)}</span>
      </div>
      <Progress value={value} />
    </div>
  );
}

function formatTokenValue(value: number | null | undefined) {
  return formatNumber(value ?? 0);
}

function formatTokenCacheRate(cachedTokens: number, promptTokens: number) {
  if (!promptTokens) {
    return formatPercent(0);
  }
  return formatPercent((cachedTokens / promptTokens) * 100);
}

export function ChatsView({ filters, options, result, selectedSessionId, details }: ChatsViewProps) {
  const router = useRouter();
  const [userId, setUserId] = useState(filters.patientId);
  const [deviceId, setDeviceId] = useState(filters.deviceId);
  const [status, setStatus] = useState(filters.status);
  const [sessionId, setSessionId] = useState(filters.sessionId);
  const [from, setFrom] = useState(filters.from);
  const [to, setTo] = useState(filters.to);
  const [responseSource, setResponseSource] = useState(filters.responseSource);
  const [endingSessionId, setEndingSessionId] = useState<string | null>(null);
  const [endError, setEndError] = useState("");
  const [exportStatus, setExportStatus] = useState("");
  const [exportMenuOpen, setExportMenuOpen] = useState(false);
  const sectionRefs = useRef<Record<string, HTMLElement | null>>({});
  const transcriptScrollRef = useRef<HTMLDivElement | null>(null);
  const exportMenuRef = useRef<HTMLDivElement | null>(null);

  const detailBySessionId = useMemo(() => {
    return new Map(details.map((item) => [item.session.sessionId, item]));
  }, [details]);
  const orderedDetails = useMemo(
    () => result.items.flatMap((item) => {
      const sessionDetail = detailBySessionId.get(item.sessionId);
      return sessionDetail ? [sessionDetail] : [];
    }),
    [detailBySessionId, result.items],
  );
  const timelineDetails = useMemo(() => [...orderedDetails].reverse(), [orderedDetails]);
  const latestSessionId = timelineDetails[timelineDetails.length - 1]?.session.sessionId || "";
  const [activeSessionId, setActiveSessionId] = useState(selectedSessionId || latestSessionId);
  const activeDetail = detailBySessionId.get(activeSessionId) ?? timelineDetails[timelineDetails.length - 1] ?? null;
  const exportText = useMemo(() => buildTranscriptExportText(timelineDetails), [timelineDetails]);
  const simpleExportText = useMemo(() => buildSimpleTranscriptExportText(timelineDetails), [timelineDetails]);
  const exportFilename = useMemo(() => buildTranscriptFilename(timelineDetails), [timelineDetails]);
  const canExportTranscript = timelineDetails.length > 0;

  useEffect(() => {
    const nextActive = selectedSessionId || latestSessionId;
    setActiveSessionId(nextActive);
  }, [latestSessionId, selectedSessionId]);

  useEffect(() => {
    if (!exportStatus) {
      return;
    }

    const timeoutId = window.setTimeout(() => setExportStatus(""), 2000);
    return () => window.clearTimeout(timeoutId);
  }, [exportStatus]);

  useEffect(() => {
    if (!canExportTranscript) {
      setExportMenuOpen(false);
    }
  }, [canExportTranscript]);

  useEffect(() => {
    if (!exportMenuOpen) {
      return;
    }

    function handlePointerDown(event: MouseEvent) {
      const target = event.target;
      if (target instanceof Node && exportMenuRef.current?.contains(target)) {
        return;
      }
      setExportMenuOpen(false);
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setExportMenuOpen(false);
      }
    }

    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);

    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [exportMenuOpen]);

  useEffect(() => {
    const root = transcriptScrollRef.current;
    if (!root || timelineDetails.length === 0) {
      return;
    }

    const targetSessionId = selectedSessionId || latestSessionId;
    const frameId = window.requestAnimationFrame(() => {
      if (selectedSessionId && sectionRefs.current[targetSessionId]) {
        sectionRefs.current[targetSessionId]?.scrollIntoView({ block: "start" });
        return;
      }

      root.scrollTop = root.scrollHeight;
    });

    return () => window.cancelAnimationFrame(frameId);
  }, [latestSessionId, selectedSessionId, timelineDetails]);

  useEffect(() => {
    const root = transcriptScrollRef.current;
    if (!root || timelineDetails.length === 0) {
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        const visibleEntry = entries
          .filter((entry) => entry.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
        const visibleSessionId = visibleEntry?.target.getAttribute("data-session-id");
        if (visibleSessionId) {
          setActiveSessionId(visibleSessionId);
        }
      },
      {
        root,
        rootMargin: "-20% 0px -55% 0px",
        threshold: [0.15, 0.35, 0.6],
      },
    );

    for (const item of timelineDetails) {
      const element = sectionRefs.current[item.session.sessionId];
      if (element) {
        observer.observe(element);
      }
    }

    return () => observer.disconnect();
  }, [timelineDetails]);

  function apply(next: Partial<DashboardFilters> = {}) {
    const query = toSearchParams({
      ...filters,
      patientId: userId,
      deviceId,
      status,
      sessionId,
      responseSource,
      from: from || filters.from,
      to: to || filters.to,
      page: 1,
      ...next,
    });
    router.push(`/chats?${query}`);
  }

  async function endSession(session: SessionListItem) {
    if (!session.canEndManually || endingSessionId) {
      return;
    }

    const confirmed = window.confirm(`End session ${session.sessionId.slice(0, 8)} now?`);
    if (!confirmed) {
      return;
    }

    setEndError("");
    setEndingSessionId(session.sessionId);

    try {
      const response = await fetch(`/api/conversations/${encodeURIComponent(session.sessionId)}/end`, {
        method: "POST",
      });

      if (!response.ok) {
        const payload = (await response.json().catch(() => null)) as { error?: string } | null;
        throw new Error(payload?.error ?? "Could not end session");
      }

      router.refresh();
    } catch (error) {
      setEndError(error instanceof Error ? error.message : "Could not end session");
    } finally {
      setEndingSessionId(null);
    }
  }

  function selectSession(nextSessionId: string) {
    setActiveSessionId(nextSessionId);
    sectionRefs.current[nextSessionId]?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function copyTranscript(text: string, status: string) {
    if (!canExportTranscript) {
      return;
    }

    try {
      await writeClipboardText(text);
      setExportStatus(status);
    } catch {
      setExportStatus("Copy failed");
    }
  }

  function downloadTranscript() {
    if (!canExportTranscript) {
      return;
    }

    const blob = new Blob([exportText], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = exportFilename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
    setExportStatus("Downloaded");
  }

  function renderManualEndButton(session: SessionListItem, label = "End") {
    return (
      <Button
        type="button"
        size="sm"
        variant="outline"
        disabled={!session.canEndManually || (endingSessionId !== null && endingSessionId !== session.sessionId)}
        title={getManualEndButtonTitle(session)}
        onClick={(event) => {
          event.preventDefault();
          event.stopPropagation();
          void endSession(session);
        }}
      >
        {endingSessionId === session.sessionId ? "Ending..." : label}
      </Button>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold">Chats</h1>
        <p className="text-sm text-muted-foreground">Inspect transcripts, response sources, cache hits, and turn metadata.</p>
      </div>

      <Card>
        <CardContent className="p-5">
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-7">
            <Field label="User">
              <Select
                value={userId}
                onChange={(event) => {
                  setUserId(event.currentTarget.value);
                  setDeviceId("");
                }}
              >
                <option value="">All users</option>
                {options.users.map((user) => (
                  <option key={user.value} value={user.value}>
                    {user.label}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Device">
              <Select value={deviceId} onChange={(event) => setDeviceId(event.currentTarget.value)} disabled={!userId}>
                <option value="">{userId ? "All devices" : "Select user first"}</option>
                {options.devices.map((device) => (
                  <option key={device} value={device}>
                    {device}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Status">
              <Select value={status} onChange={(event) => setStatus(event.currentTarget.value)}>
                <option value="">All</option>
                <option value="active">Active</option>
                <option value="ended">Ended</option>
                <option value="completed">Completed</option>
                <option value="started">Started</option>
              </Select>
            </Field>
            <Field label="Session">
              <Input value={sessionId} onChange={(event) => setSessionId(event.currentTarget.value)} placeholder="Session id" />
            </Field>
            <Field label="Source">
              <Input value={responseSource} onChange={(event) => setResponseSource(event.currentTarget.value)} placeholder="Response source" />
            </Field>
            <Field label="From">
              <Input type="date" value={from} onChange={(event) => setFrom(event.currentTarget.value)} />
            </Field>
            <Field label="To">
              <Input type="date" value={to} onChange={(event) => setTo(event.currentTarget.value)} />
            </Field>
          </div>

          <div className="mt-4 flex flex-wrap gap-2">
            <Button onClick={() => apply()}>Apply filters</Button>
            <Button asChild variant="outline">
              <Link href="/chats">Reset</Link>
            </Button>
          </div>
        </CardContent>
      </Card>

      {endError ? (
        <Alert variant="destructive" className="flex items-center gap-2">
          <AlertCircle className="h-4 w-4" />
          {endError}
        </Alert>
      ) : null}

      <div className="grid gap-4 xl:grid-cols-[280px_minmax(0,1.35fr)_minmax(360px,0.85fr)]">
        <Card className="xl:h-[calc(100vh-220px)]">
          <CardHeader className="flex-row items-center justify-between space-y-0">
            <CardTitle>Sessions</CardTitle>
            <span className="text-sm text-muted-foreground">{result.total}</span>
          </CardHeader>
          <CardContent className="flex h-[520px] flex-col gap-3 xl:h-[calc(100%-72px)]">
            <ScrollArea className="min-h-0 flex-1 pr-3">
              <div className="space-y-2">
                {result.items.map((item) => {
                  const active = activeSessionId === item.sessionId;

                  return (
                    <button
                      key={item.sessionId}
                      type="button"
                      onClick={() => selectSession(item.sessionId)}
                      className={cn(
                        "block w-full rounded-lg border bg-background p-3 text-left text-sm transition-colors hover:bg-accent",
                        active && "border-primary bg-primary/5",
                      )}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="font-medium">{formatSessionStamp(item.startedAt)}</div>
                          <div className="font-mono text-xs text-muted-foreground">{item.sessionId.slice(0, 8)}</div>
                        </div>
                        <Badge variant={item.status === "active" ? "success" : "secondary"}>{item.status}</Badge>
                      </div>
                      <div className="mt-2 flex flex-wrap gap-1">
                        <Badge variant="outline">{item.turnCount} turns</Badge>
                        {item.semanticCacheTurns + item.smallTalkCacheTurns > 0 ? (
                          <Badge variant="success">{item.semanticCacheTurns + item.smallTalkCacheTurns} cache</Badge>
                        ) : null}
                      </div>
                    </button>
                  );
                })}
                {result.items.length === 0 ? (
                  <p className="rounded-lg border border-dashed p-4 text-sm text-muted-foreground">
                    No chats match the current filters.
                  </p>
                ) : null}
              </div>
            </ScrollArea>

            <div className="flex items-center justify-between gap-2">
              <Button asChild variant="outline" size="sm" aria-disabled={result.page <= 1}>
                <Link href={result.page <= 1 ? "#" : `/chats?${withSelection(filters, result.page - 1, activeSessionId)}`}>
                  Prev
                </Link>
              </Button>
              <span className="text-sm text-muted-foreground">
                {result.page}/{result.totalPages}
              </span>
              <Button asChild variant="outline" size="sm" aria-disabled={result.page >= result.totalPages}>
                <Link
                  href={result.page >= result.totalPages ? "#" : `/chats?${withSelection(filters, result.page + 1, activeSessionId)}`}
                >
                  Next
                </Link>
              </Button>
            </div>
          </CardContent>
        </Card>

        <Card className="xl:h-[calc(100vh-220px)]">
          <CardHeader className="flex-row items-start justify-between gap-3 space-y-0">
            <div>
              <CardTitle>Transcript</CardTitle>
              <p className="mt-1 text-sm text-muted-foreground">
                {canExportTranscript ? `${timelineDetails.length} loaded session${timelineDetails.length === 1 ? "" : "s"}` : "No loaded sessions"}
              </p>
            </div>
            <div className="flex flex-wrap items-center justify-end gap-2">
              {exportStatus ? <span className="text-xs text-muted-foreground">{exportStatus}</span> : null}
              <div ref={exportMenuRef} className="relative">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={!canExportTranscript}
                  aria-haspopup="menu"
                  aria-expanded={exportMenuOpen}
                  aria-label="Open export options"
                  onClick={() => setExportMenuOpen((open) => !open)}
                >
                  <Download className="h-4 w-4" />
                  Export
                  <ChevronDown className="h-3.5 w-3.5" />
                </Button>
                {exportMenuOpen ? (
                  <div
                    role="menu"
                    className="absolute right-0 top-full z-20 mt-2 w-44 rounded-md border bg-popover p-1 text-popover-foreground shadow-lg"
                  >
                    <button
                      type="button"
                      role="menuitem"
                      className="flex w-full items-center gap-2 rounded-sm px-3 py-2 text-left text-sm hover:bg-accent hover:text-accent-foreground"
                      onClick={() => {
                        setExportMenuOpen(false);
                        void copyTranscript(exportText, "Copied");
                      }}
                    >
                      <Copy className="h-4 w-4" />
                      Copy full
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="flex w-full items-center gap-2 rounded-sm px-3 py-2 text-left text-sm hover:bg-accent hover:text-accent-foreground"
                      onClick={() => {
                        setExportMenuOpen(false);
                        void copyTranscript(simpleExportText, "Simple copied");
                      }}
                    >
                      <Copy className="h-4 w-4" />
                      Copy simple
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="flex w-full items-center gap-2 rounded-sm px-3 py-2 text-left text-sm hover:bg-accent hover:text-accent-foreground"
                      onClick={() => {
                        setExportMenuOpen(false);
                        downloadTranscript();
                      }}
                    >
                      <Download className="h-4 w-4" />
                      Download TXT
                    </button>
                  </div>
                ) : null}
              </div>
            </div>
          </CardHeader>
          {timelineDetails.length === 0 ? (
            <CardContent className="grid h-[520px] place-items-center text-sm text-muted-foreground xl:h-[calc(100%-88px)]">
              No transcript data is available for the current filters.
            </CardContent>
          ) : (
            <CardContent className="h-[520px] p-4 xl:h-[calc(100%-88px)]">
              <div ref={transcriptScrollRef} className="h-full overflow-y-auto pr-3">
                <div className="space-y-8">
                  {timelineDetails.map((sessionDetail) => {
                    const transcriptEntries = buildTranscriptEntries(sessionDetail);
                    return (
                      <section
                        key={sessionDetail.session.sessionId}
                        ref={(element) => {
                          sectionRefs.current[sessionDetail.session.sessionId] = element;
                        }}
                        data-session-id={sessionDetail.session.sessionId}
                        className="scroll-mt-4"
                      >
                        <div className="sticky top-0 z-10 mb-4 border-b bg-card/95 py-3 backdrop-blur">
                          <div className="flex flex-wrap items-center justify-between gap-3">
                            <div>
                              <div className="font-semibold">{formatSessionStamp(sessionDetail.session.startedAt)}</div>
                              <div className="text-xs text-muted-foreground">
                                {sessionDetail.session.userDisplayName}
                                {sessionDetail.session.deviceId ? ` - Device ${sessionDetail.session.deviceId}` : ""}
                              </div>
                            </div>
                            <div className="flex flex-wrap items-center gap-2">
                              <Badge variant={sessionDetail.session.status === "active" ? "success" : "secondary"}>
                                {sessionDetail.session.status}
                              </Badge>
                              <Badge variant="outline">{sessionDetail.session.turnCount} turns</Badge>
                              {sessionDetail.session.canEndManually ? renderManualEndButton(sessionDetail.session, "End session") : null}
                            </div>
                          </div>
                        </div>

                        <div className="space-y-3">
                          {transcriptEntries.length === 0 ? (
                            <p className="rounded-lg border border-dashed p-4 text-sm text-muted-foreground">
                              No messages or completed turn responses are available for this session.
                            </p>
                          ) : (
                            transcriptEntries.map((entry) => (
                              <article
                                key={entry.key}
                                className={cn(
                                  "rounded-lg border p-4",
                                  entry.role === "assistant" ? "mr-10 bg-secondary/50" : "ml-10 bg-accent/55",
                                )}
                              >
                                <div className="mb-2 flex items-center justify-between gap-2">
                                  <div className="flex flex-wrap gap-2">
                                    <Badge variant={entry.role === "assistant" ? "default" : "success"}>{entry.role}</Badge>
                                    {entry.source ? <SourceBadge source={entry.source} /> : null}
                                  </div>
                                  <span className="text-xs text-muted-foreground">{formatDateTime(entry.createdAt)}</span>
                                </div>
                                <p className="whitespace-pre-wrap text-sm leading-6">{entry.text}</p>
                              </article>
                            ))
                          )}
                        </div>
                      </section>
                    );
                  })}
                </div>
              </div>
            </CardContent>
          )}
        </Card>

        <Card className="xl:h-[calc(100vh-220px)]">
          {!activeDetail ? (
            <CardContent className="grid h-[520px] place-items-center text-sm text-muted-foreground">
              Session diagnostics will appear here.
            </CardContent>
          ) : (
            <>
              <CardHeader>
                <CardTitle>Turn Diagnostics</CardTitle>
                <p className="text-sm text-muted-foreground">
                  {formatSessionStamp(activeDetail.session.startedAt)} - {activeDetail.session.sessionId.slice(0, 8)}
                </p>
              </CardHeader>
              <CardContent className="h-[calc(100%-72px)]">
                <ScrollArea className="h-full pr-3">
                  <div className="space-y-5">
                    <div className="grid gap-3 sm:grid-cols-3">
                      <div>
                        <p className="text-xs text-muted-foreground">Turns</p>
                        <p className="text-xl font-bold">{activeDetail.session.turnCount}</p>
                      </div>
                      <div>
                        <p className="text-xs text-muted-foreground">Messages</p>
                        <p className="text-xl font-bold">{activeDetail.session.messageCount}</p>
                      </div>
                      <div>
                        <p className="text-xs text-muted-foreground">Duration</p>
                        <p className="text-xl font-bold">{formatDuration(activeDetail.session.durationSeconds)}</p>
                      </div>
                    </div>

                    <div className="space-y-3">
                      <Score label="KB hit rate" value={activeDetail.insights.kbHitRate} />
                      <Score label="Semantic cache" value={activeDetail.insights.semanticCacheRate} />
                      <Score label="Small-talk cache" value={activeDetail.insights.smallTalkCacheRate} />
                      <Score label="Web search" value={activeDetail.insights.webSearchRate} />
                    </div>

                    <Separator />

                    <div>
                      <h3 className="mb-2 text-sm font-semibold">Response sources</h3>
                      <div className="flex flex-wrap gap-2">
                        {activeDetail.insights.responseSourceCounts.map((item) => (
                          <SourceBadge key={item.label} source={`${item.label} (${item.value})`} />
                        ))}
                        {activeDetail.insights.responseSourceCounts.length === 0 ? (
                          <p className="text-sm text-muted-foreground">No response sources recorded.</p>
                        ) : null}
                      </div>
                    </div>

                    <Separator />

                    <div className="space-y-3">
                      {activeDetail.turns.map((turn) => (
                        <article key={turn.turnId} className="rounded-lg border bg-background p-4">
                          <div className="mb-3 flex flex-wrap gap-2">
                            <Badge variant="secondary">{turn.status}</Badge>
                            <SourceBadge source={turn.responseSource} />
                            {turn.semanticCacheHit ? <Badge variant="success">semantic cache</Badge> : null}
                            {turn.smallTalkCacheHit ? <Badge variant="success">small-talk cache</Badge> : null}
                            {turn.needsWebSearch ? <Badge variant="warning">web search</Badge> : null}
                          </div>
                          <div className="space-y-3 text-sm">
                            <div>
                              <p className="text-xs font-semibold uppercase text-muted-foreground">Query</p>
                              <p>{turn.rawQuery}</p>
                            </div>
                            <div>
                              <p className="text-xs font-semibold uppercase text-muted-foreground">Normalized</p>
                              <p>{turn.normalizedQueries?.join(", ") || "-"}</p>
                            </div>
                            <div>
                              <p className="text-xs font-semibold uppercase text-muted-foreground">Classification</p>
                              <p>
                                {turn.classification
                                  ?.map((item) => `${item.intent} / ${item.category} / ${item.subcategory}`)
                                  .join(" | ") || "-"}
                              </p>
                            </div>
                            <div>
                              <p className="text-xs font-semibold uppercase text-muted-foreground">Cache</p>
                              <p>
                                semantic {turn.semanticCacheScore == null ? "-" : formatPercent(turn.semanticCacheScore * 100)}
                                {turn.semanticCacheMode ? ` (${turn.semanticCacheMode})` : ""}; small-talk{" "}
                                {turn.smallTalkCacheScore == null ? "-" : formatPercent(turn.smallTalkCacheScore * 100)}
                              </p>
                            </div>
                            <div>
                              <p className="text-xs font-semibold uppercase text-muted-foreground">OpenAI tokens</p>
                              <div className="mt-1 grid gap-2 sm:grid-cols-2">
                                <p>Total {formatTokenValue(turn.openaiTotalTokens)}</p>
                                <p>Input {formatTokenValue(turn.openaiPromptTokens)}</p>
                                <p>Cached {formatTokenValue(turn.openaiCachedPromptTokens)}</p>
                                <p>Uncached {formatTokenValue(turn.openaiUncachedPromptTokens)}</p>
                                <p>Output {formatTokenValue(turn.openaiCompletionTokens)}</p>
                                <p>Cache hit {formatTokenCacheRate(turn.openaiCachedPromptTokens, turn.openaiPromptTokens)}</p>
                              </div>
                              {turn.openaiReasoningTokens > 0 ? (
                                <p className="mt-1 text-muted-foreground">
                                  Reasoning {formatTokenValue(turn.openaiReasoningTokens)}
                                </p>
                              ) : null}
                              {turn.openaiTokenUsage.length > 0 ? (
                                <div className="mt-2 space-y-1 text-xs text-muted-foreground">
                                  {turn.openaiTokenUsage.map((entry, index) => (
                                    <div
                                      key={`${turn.turnId}-${entry.phase}-${index}`}
                                      className="grid gap-1 rounded-md bg-secondary/60 px-2 py-1 sm:grid-cols-[minmax(0,1fr)_auto]"
                                    >
                                      <span className="truncate">
                                        {entry.phase.replaceAll("_", " ")}
                                        {entry.status && entry.status !== "completed" ? ` · ${entry.status}` : ""}
                                        {entry.prompt_cache_key ? ` / ${entry.prompt_cache_key}` : ""}
                                      </span>
                                      <span>
                                        {formatTokenValue(entry.prompt_tokens)} input,{" "}
                                        {formatTokenValue(entry.cached_prompt_tokens)} cached,{" "}
                                        {formatTokenValue(entry.completion_tokens)} output,{" "}
                                        {formatTokenValue(entry.total_tokens)} total
                                      </span>
                                    </div>
                                  ))}
                                </div>
                              ) : null}
                            </div>
                            <div>
                              <p className="text-xs font-semibold uppercase text-muted-foreground">Response</p>
                              <p className="whitespace-pre-wrap leading-6">
                                {turn.finalResponseText || turn.smallTalkResponse || turn.calmingResponse || "-"}
                              </p>
                            </div>
                          </div>
                        </article>
                      ))}
                    </div>
                  </div>
                </ScrollArea>
              </CardContent>
            </>
          )}
        </Card>
      </div>
    </div>
  );
}
