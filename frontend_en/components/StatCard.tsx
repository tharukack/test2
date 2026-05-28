import { Card, CardContent } from "@/components/ui/card";

type StatCardProps = {
  label: string;
  value: string;
};

export function StatCard({ label, value }: StatCardProps) {
  return (
    <Card>
      <CardContent className="p-5">
        <span className="text-sm text-muted-foreground">{label}</span>
        <strong className="mt-2 block text-2xl">{value}</strong>
      </CardContent>
    </Card>
  );
}
