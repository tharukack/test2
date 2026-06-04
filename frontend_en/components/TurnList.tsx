import { SourceBadge } from "@/components/SourceBadge";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatDateTime, formatDuration, formatPercent } from "@/lib/format";
import { SessionTurn } from "@/lib/types";

type TurnListProps = {
  turns: SessionTurn[];
};

function formatScore(value: number | null) {
  if (value === null || Number.isNaN(value)) {
    return "-";
  }
  return formatPercent(value * 100);
}

export function TurnList({ turns }: TurnListProps) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Turn processing</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {turns.length === 0 ? (
          <p className="text-sm text-muted-foreground">No turns for this session.</p>
        ) : (
          turns.map((turn) => (
            <article key={turn.turnId} className="rounded-lg border bg-background p-4">
              <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap gap-2">
                  <Badge variant="secondary">{turn.status}</Badge>
                  <SourceBadge source={turn.responseSource} />
                  {turn.isSmallTalk ? <Badge variant="outline">small talk</Badge> : null}
                  {turn.needsWebSearch ? <Badge variant="warning">web search</Badge> : null}
                  {turn.cleanRetry ? <Badge variant="warning">clean retry</Badge> : null}
                  {turn.cleanRepaired ? <Badge variant="outline">clean repaired</Badge> : null}
                  {turn.cleanReask ? <Badge variant="destructive">clean re-ask</Badge> : null}
                  {turn.semanticCacheHit ? <Badge variant="success">semantic cache</Badge> : null}
                  {turn.smallTalkCacheHit ? <Badge variant="success">small-talk cache</Badge> : null}
                </div>
                <time className="text-xs text-muted-foreground">{formatDateTime(turn.createdAt)}</time>
              </div>

              <div className="grid gap-4 lg:grid-cols-2">
                <div>
                  <h3 className="text-xs font-semibold uppercase text-muted-foreground">Raw query</h3>
                  <p className="mt-1 text-sm">{turn.rawQuery}</p>
                </div>
                <div>
                  <h3 className="text-xs font-semibold uppercase text-muted-foreground">Normalized queries</h3>
                  <p className="mt-1 text-sm">{turn.normalizedQueries?.join(", ") || "-"}</p>
                </div>
                <div>
                  <h3 className="text-xs font-semibold uppercase text-muted-foreground">Classification</h3>
                  <p className="mt-1 text-sm">
                    {turn.classification
                      ?.map((item) => `${item.intent} / ${item.category} / ${item.subcategory}`)
                      .join(" | ") || "-"}
                  </p>
                </div>
                <div>
                  <h3 className="text-xs font-semibold uppercase text-muted-foreground">Cache details</h3>
                  <p className="mt-1 text-sm">
                    Semantic {formatScore(turn.semanticCacheScore)}
                    {turn.semanticCacheMode ? ` (${turn.semanticCacheMode})` : ""}; small-talk{" "}
                    {formatScore(turn.smallTalkCacheScore)}
                  </p>
                </div>
                <div>
                  <h3 className="text-xs font-semibold uppercase text-muted-foreground">KB item IDs</h3>
                  <p className="mt-1 text-sm">{turn.kbItemIds?.join(", ") || "-"}</p>
                </div>
                <div>
                  <h3 className="text-xs font-semibold uppercase text-muted-foreground">Duration</h3>
                  <p className="mt-1 text-sm">{formatDuration(turn.durationSeconds)}</p>
                </div>
                <div className="lg:col-span-2">
                  <h3 className="text-xs font-semibold uppercase text-muted-foreground">Final response</h3>
                  <p className="mt-1 whitespace-pre-wrap text-sm leading-6">
                    {turn.finalResponseText || turn.smallTalkResponse || turn.calmingResponse || "-"}
                  </p>
                </div>
              </div>
            </article>
          ))
        )}
      </CardContent>
    </Card>
  );
}
