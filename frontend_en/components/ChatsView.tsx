"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ReactNode, useState } from "react";
import { AlertCircle } from "lucide-react";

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
import { formatDateTime, formatDuration, formatPercent } from "@/lib/format";
import { toSearchParams } from "@/lib/filters";
import { ChatsFilterOptions, DashboardFilters, SessionDetail, SessionListItem, SessionListResult } from "@/lib/types";
import { cn } from "@/lib/utils";

type ChatsViewProps = {
  filters: DashboardFilters;
  options: ChatsFilterOptions;
  result: SessionListResult;
  selectedSessionId: string;
  detail: SessionDetail | null;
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

export function ChatsView({ filters, options, result, selectedSessionId, detail }: ChatsViewProps) {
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
                  const active = selectedSessionId === item.sessionId;
                  const href = `/chats?${withSelection(filters, result.page, item.sessionId)}`;

                  return (
                    <Link
                      key={item.sessionId}
                      href={href}
                      className={cn(
                        "block rounded-lg border bg-background p-3 text-sm transition-colors hover:bg-accent",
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
                    </Link>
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
                <Link href={result.page <= 1 ? "#" : `/chats?${withSelection(filters, result.page - 1, selectedSessionId)}`}>
                  Prev
                </Link>
              </Button>
              <span className="text-sm text-muted-foreground">
                {result.page}/{result.totalPages}
              </span>
              <Button asChild variant="outline" size="sm" aria-disabled={result.page >= result.totalPages}>
                <Link
                  href={result.page >= result.totalPages ? "#" : `/chats?${withSelection(filters, result.page + 1, selectedSessionId)}`}
                >
                  Next
                </Link>
              </Button>
            </div>
          </CardContent>
        </Card>

        <Card className="xl:h-[calc(100vh-220px)]">
          {!detail ? (
            <CardContent className="grid h-[520px] place-items-center text-sm text-muted-foreground">
              Select a session to inspect the full transcript.
            </CardContent>
          ) : (
            <>
              <CardHeader className="flex-row items-start justify-between gap-3 space-y-0">
                <div>
                  <CardTitle>Transcript</CardTitle>
                  <p className="mt-1 text-sm text-muted-foreground">
                    {detail.session.userDisplayName}
                    {detail.session.deviceId ? ` - Device ${detail.session.deviceId}` : ""}
                  </p>
                </div>
                <div className="flex flex-wrap justify-end gap-2">
                  <Badge variant={detail.session.status === "active" ? "success" : "secondary"}>{detail.session.status}</Badge>
                  {renderManualEndButton(detail.session, "End session")}
                </div>
              </CardHeader>
              <CardContent className="h-[calc(100%-88px)]">
                <ScrollArea className="h-full pr-3">
                  <div className="space-y-3">
                    {detail.messages.length === 0 ? (
                      <p className="text-sm text-muted-foreground">No messages available for this session.</p>
                    ) : (
                      detail.messages.map((message) => (
                        <article
                          key={message.messageId}
                          className={cn(
                            "rounded-lg border p-4",
                            message.role === "assistant" ? "mr-10 bg-secondary/50" : "ml-10 bg-accent/55",
                          )}
                        >
                          <div className="mb-2 flex items-center justify-between gap-2">
                            <Badge variant={message.role === "assistant" ? "default" : "success"}>{message.role}</Badge>
                            <span className="text-xs text-muted-foreground">{formatDateTime(message.createdAt)}</span>
                          </div>
                          <p className="whitespace-pre-wrap text-sm leading-6">{message.text}</p>
                        </article>
                      ))
                    )}
                  </div>
                </ScrollArea>
              </CardContent>
            </>
          )}
        </Card>

        <Card className="xl:h-[calc(100vh-220px)]">
          {!detail ? (
            <CardContent className="grid h-[520px] place-items-center text-sm text-muted-foreground">
              Session diagnostics will appear here.
            </CardContent>
          ) : (
            <>
              <CardHeader>
                <CardTitle>Turn Diagnostics</CardTitle>
              </CardHeader>
              <CardContent className="h-[calc(100%-72px)]">
                <ScrollArea className="h-full pr-3">
                  <div className="space-y-5">
                    <div className="grid gap-3 sm:grid-cols-3">
                      <div>
                        <p className="text-xs text-muted-foreground">Turns</p>
                        <p className="text-xl font-bold">{detail.session.turnCount}</p>
                      </div>
                      <div>
                        <p className="text-xs text-muted-foreground">Messages</p>
                        <p className="text-xl font-bold">{detail.session.messageCount}</p>
                      </div>
                      <div>
                        <p className="text-xs text-muted-foreground">Duration</p>
                        <p className="text-xl font-bold">{formatDuration(detail.session.durationSeconds)}</p>
                      </div>
                    </div>

                    <div className="space-y-3">
                      <Score label="KB hit rate" value={detail.insights.kbHitRate} />
                      <Score label="Semantic cache" value={detail.insights.semanticCacheRate} />
                      <Score label="Small-talk cache" value={detail.insights.smallTalkCacheRate} />
                      <Score label="Web search" value={detail.insights.webSearchRate} />
                    </div>

                    <Separator />

                    <div>
                      <h3 className="mb-2 text-sm font-semibold">Response sources</h3>
                      <div className="flex flex-wrap gap-2">
                        {detail.insights.responseSourceCounts.map((item) => (
                          <SourceBadge key={item.label} source={`${item.label} (${item.value})`} />
                        ))}
                        {detail.insights.responseSourceCounts.length === 0 ? (
                          <p className="text-sm text-muted-foreground">No response sources recorded.</p>
                        ) : null}
                      </div>
                    </div>

                    <Separator />

                    <div className="space-y-3">
                      {detail.turns.map((turn) => (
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
