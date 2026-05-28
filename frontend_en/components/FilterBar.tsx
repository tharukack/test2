import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { DashboardFilters } from "@/lib/types";

type FilterBarProps = {
  filters: DashboardFilters;
};

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="space-y-2">
      <Label>{label}</Label>
      {children}
    </div>
  );
}

export function FilterBar({ filters }: FilterBarProps) {
  return (
    <Card>
      <CardContent className="p-5">
        <form className="grid gap-4 md:grid-cols-2 xl:grid-cols-4" method="get">
          <Field label="From">
            <Input name="from" type="date" defaultValue={filters.from} />
          </Field>
          <Field label="To">
            <Input name="to" type="date" defaultValue={filters.to} />
          </Field>
          <Field label="Patient ID">
            <Input name="patientId" defaultValue={filters.patientId} placeholder="Search patient" />
          </Field>
          <Field label="Session ID">
            <Input name="sessionId" defaultValue={filters.sessionId} placeholder="Search session" />
          </Field>
          <Field label="Device ID">
            <Input name="deviceId" defaultValue={filters.deviceId} placeholder="Search device" />
          </Field>
          <Field label="Status">
            <Select name="status" defaultValue={filters.status}>
              <option value="">All</option>
              <option value="active">Active</option>
              <option value="ended">Ended</option>
              <option value="completed">Completed</option>
              <option value="started">Started</option>
            </Select>
          </Field>
          <Field label="Small talk">
            <Select name="isSmallTalk" defaultValue={filters.isSmallTalk}>
              <option value="">All</option>
              <option value="true">True</option>
              <option value="false">False</option>
            </Select>
          </Field>
          <Field label="Web search">
            <Select name="needsWebSearch" defaultValue={filters.needsWebSearch}>
              <option value="">All</option>
              <option value="true">True</option>
              <option value="false">False</option>
            </Select>
          </Field>
          <Field label="Synced to HB">
            <Select name="syncedWithHb" defaultValue={filters.syncedWithHb}>
              <option value="">All</option>
              <option value="true">True</option>
              <option value="false">False</option>
            </Select>
          </Field>
          <Field label="Intent">
            <Input name="intent" defaultValue={filters.intent} placeholder="Intent contains" />
          </Field>
          <Field label="Category">
            <Input name="category" defaultValue={filters.category} placeholder="Category contains" />
          </Field>
          <Field label="Response source">
            <Input name="responseSource" defaultValue={filters.responseSource} placeholder="Source contains" />
          </Field>
          <input type="hidden" name="page" value="1" />
          <input type="hidden" name="pageSize" value={String(filters.pageSize)} />
          <div className="flex items-end gap-2 xl:col-span-4">
            <Button type="submit">Apply filters</Button>
            <Button asChild variant="outline">
              <a href="?">Reset</a>
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
import { ReactNode } from "react";
