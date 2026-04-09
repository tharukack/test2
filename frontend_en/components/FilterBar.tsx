import { DashboardFilters } from "@/lib/types";

type FilterBarProps = {
  filters: DashboardFilters;
};

export function FilterBar({ filters }: FilterBarProps) {
  return (
    <form className="panel filters-grid" method="get">
      <div className="field-group">
        <label htmlFor="from">From</label>
        <input id="from" name="from" type="date" defaultValue={filters.from} />
      </div>
      <div className="field-group">
        <label htmlFor="to">To</label>
        <input id="to" name="to" type="date" defaultValue={filters.to} />
      </div>
      <div className="field-group">
        <label htmlFor="patientId">Patient ID</label>
        <input id="patientId" name="patientId" defaultValue={filters.patientId} placeholder="Search patient" />
      </div>
      <div className="field-group">
        <label htmlFor="sessionId">Session ID</label>
        <input id="sessionId" name="sessionId" defaultValue={filters.sessionId} placeholder="Search session" />
      </div>
      <div className="field-group">
        <label htmlFor="deviceId">Device ID</label>
        <input id="deviceId" name="deviceId" defaultValue={filters.deviceId} placeholder="Search device" />
      </div>
      <div className="field-group">
        <label htmlFor="status">Status</label>
        <select id="status" name="status" defaultValue={filters.status}>
          <option value="">All</option>
          <option value="active">Active</option>
          <option value="ended">Ended</option>
          <option value="completed">Completed</option>
          <option value="started">Started</option>
        </select>
      </div>
      <div className="field-group">
        <label htmlFor="isSmallTalk">Small talk</label>
        <select id="isSmallTalk" name="isSmallTalk" defaultValue={filters.isSmallTalk}>
          <option value="">All</option>
          <option value="true">True</option>
          <option value="false">False</option>
        </select>
      </div>
      <div className="field-group">
        <label htmlFor="needsWebSearch">Web search</label>
        <select id="needsWebSearch" name="needsWebSearch" defaultValue={filters.needsWebSearch}>
          <option value="">All</option>
          <option value="true">True</option>
          <option value="false">False</option>
        </select>
      </div>
      <div className="field-group">
        <label htmlFor="syncedWithHb">Synced to HB</label>
        <select id="syncedWithHb" name="syncedWithHb" defaultValue={filters.syncedWithHb}>
          <option value="">All</option>
          <option value="true">True</option>
          <option value="false">False</option>
        </select>
      </div>
      <div className="field-group">
        <label htmlFor="intent">Intent</label>
        <input id="intent" name="intent" defaultValue={filters.intent} placeholder="Intent contains" />
      </div>
      <div className="field-group">
        <label htmlFor="category">Category</label>
        <input id="category" name="category" defaultValue={filters.category} placeholder="Category contains" />
      </div>
      <div className="field-group">
        <label htmlFor="subcategory">Subcategory</label>
        <input id="subcategory" name="subcategory" defaultValue={filters.subcategory} placeholder="Subcategory contains" />
      </div>
      <input type="hidden" name="page" value="1" />
      <input type="hidden" name="pageSize" value={String(filters.pageSize)} />
      <div className="filter-actions">
        <button type="submit" className="primary-button">
          Apply filters
        </button>
        <a href="?" className="ghost-button">
          Reset
        </a>
      </div>
    </form>
  );
}
