# Pipeline health page

Build a page in the admin panel for browsing runs at any level
(event → manager → job → operation), visually or through a sidebar tree.
Frontend only: all data comes from the existing `GET /logs`.

## Data

- Add `frontend/src/pipeline/runModel.js`. Turn the `/logs` response into
  one node shape used by every level:
  `{ level, id, name, status, startTime, endTime, errorMessage, details, parent, children }`
  - `level`: `'event' | 'manager' | 'job' | 'operation'`
  - `name`: `event_name` / `manager_name` / `job_name` / operation `stage`
  - `details`: the level's own extra fields (event `source`; job
    `datasource_id`, `params`; operation `action`, `record_count`)
  - `children` in run order (`position`; operations by start time)
- Export `flattenByLevel(events, level)` → every node of that level, each
  able to reach its ancestors through `parent`. An operation node with its
  ancestors is the "Operation object": its job, manager and event info are
  one hop away.
- Export `pathTo(node)` → `[event, manager, job, operation]` up to that node.

## Page

1. **List view** (default). A dropdown picks the level: Events (default),
   Managers, Jobs, Operations. A table lists every node of that level,
   newest first: name, status, start time, duration, and for non-events the
   parent names (e.g. a job row shows its manager and event). A Refresh
   button re-fetches `/logs`.
2. **Explorer view**. Clicking a row opens it here. The selection is a
   path; selecting a manager from the list opens its event's tree with that
   manager focused.
   - **Sidebar (left)**: folder-style tree of the selected event: managers →
     jobs → operations. Expanded along the focused path; clicking any item
     focuses it.
   - **Canvas (rest of the screen)**: the focused node as one large rounded
     rectangle, its children as smaller rounded rectangles inside it, in a
     wrapping grid. Clicking a child focuses it. An operation has no
     children: its rectangle shows its details (action, record count,
     error, times, plus its job's params and datasource).
   - **Back** button goes up one level; on an event it returns to the list.
     Show a breadcrumb (event / manager / job / operation) whose segments
     are also clickable.
   - Sidebar and canvas always show the same focus.

## Look

- One hue, a shade per depth: `--run-depth-0` (palest) … `--run-depth-3`,
  as CSS variables in `index.css`, with a `[data-theme='dark']` set.
- At focus depth `d`: canvas background is depth `d-1` (white for an
  event), the large rectangle is depth `d`, children are depth `d+1`. So
  drilling in visually "zooms" one shade darker.
- Status is never shown by the box color (that's the depth): use a small
  status badge (Completed / Running / Queued / Failed / Skipped) on every
  rectangle, sidebar item and list row. Failed boxes also get a red
  border.
- Each rectangle shows name, status badge, duration, and a child summary
  (e.g. "3 jobs · 1 failed"; record count for an operation).

## Components (`frontend/src/pipeline/`)

- `PipelineHealthPage` — takes the `/logs` events from `AdminConsole`
  (which already fetches them and handles auth errors), holds level +
  focused node, switches list ↔ explorer.
- `RunList` — level dropdown + table.
- `RunExplorer` — layout: `RunTreeSidebar` + `RunCanvas`, back + breadcrumb.
- `RunTreeSidebar` — recursive `RunTreeItem`.
- `RunCanvas` — renders the focused node as a `RunRectangle` with child
  `RunRectangle`s, or `OperationDetails` for a leaf.
- `RunRectangle` — the one reusable box: `node`, `depth`, `onSelect`,
  `children`. Depth picks the shade.
- `StatusBadge` — shared by list, sidebar and rectangles.

No per-level `EventView`/`ManagerView` components: the levels differ only
in depth and labels, so a `LEVELS` config (label, plural, child label)
drives one set of components.

Wire `PipelineHealthPage` into the admin panel as a second tab next to the
existing run controls/log. No router: keep the selection in component state.

## Out of scope

Backend changes, auto-polling, history beyond the 50 events `/logs`
returns.

## Done when

- `npm run lint` and `npm run build` pass in `frontend/`.
- In the browser, with real `/logs` data: each list level opens the right
  focus; drilling via canvas and via sidebar stay in sync; Back and
  breadcrumb walk up to the list; shades step darker per level in light
  and dark themes; a failed run is easy to spot at every level.
