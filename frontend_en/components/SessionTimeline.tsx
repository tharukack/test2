import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatDateTime } from "@/lib/format";
import { SessionMessage } from "@/lib/types";

type SessionTimelineProps = {
  messages: SessionMessage[];
};

export function SessionTimeline({ messages }: SessionTimelineProps) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Message timeline</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {messages.length === 0 ? (
          <p className="text-sm text-muted-foreground">No messages for this session.</p>
        ) : (
          messages.map((message) => (
            <article key={message.messageId} className="rounded-lg border bg-background p-4">
              <div className="mb-2 flex items-center justify-between gap-3">
                <div className="flex gap-2">
                  <Badge variant={message.role === "assistant" ? "default" : "success"}>{message.role}</Badge>
                  {message.syncedWithHb ? <Badge variant="outline">synced</Badge> : null}
                </div>
                <time className="text-xs text-muted-foreground">{formatDateTime(message.createdAt)}</time>
              </div>
              <p className="whitespace-pre-wrap text-sm leading-6">{message.text}</p>
            </article>
          ))
        )}
      </CardContent>
    </Card>
  );
}
